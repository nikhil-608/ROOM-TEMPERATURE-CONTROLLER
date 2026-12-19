#!/usr/bin/env python3

import os
import json
import logging
from datetime import datetime, timedelta, timezone

# Flask/SQLAlchemy/Dash Dependencies
from flask import Flask, request, jsonify, render_template
from sqlalchemy.orm import sessionmaker
from sqlalchemy.sql import func
from werkzeug.security import check_password_hash, generate_password_hash

# Dash Imports
from dash import Dash, html, dcc, Output, Input, State, callback_context
import plotly.express as px
import pandas as pd

# Import Database Models and Engine from the setup file
from database_setup import Base, ENGINE, User, Device, Feed, Datapoint, Command, Event

# --- 1. CONFIGURATION AND INITIALIZATION ---

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

SERVER_IP = os.getenv("BIND_ADDRESS", "127.0.0.1")
SERVER_PORT = 8050 # Spec: http://localhost:8050

# Database setup
Base.metadata.bind = ENGINE
DBSession = sessionmaker(bind=ENGINE)

# Flask application initialization
server = Flask(__name__)
app = Dash(__name__, server=server, url_base_pathname='/dashboard/') 

# --- 2. HELPER FUNCTIONS ---

def get_session():
    """Returns a new database session."""
    return DBSession()

def verify_device_key(device_name, key_in):
    """Verifies the DEVICE_KEY against the hashed key in the database."""
    session = get_session()
    device = session.query(Device).filter_by(name=device_name).first()
    session.close()
    
    if not device:
        return False, None
    
    # Use Werkzeug to check the key (device.hashed_key stores the hash)
    # Spec: Per-device keys (hashed) + user auth (Werkzeug)
    if check_password_hash(device.hashed_key, key_in):
        return True, device
    
    return False, None

def log_event(event_type, message, device_id=None):
    """Saves an event to the events table (Spec: Timeline / Event Log)."""
    session = get_session()
    new_event = Event(
        type=event_type, 
        message=message, 
        device_id=device_id, 
        timestamp=datetime.now(timezone.utc).replace(tzinfo=None)
    )
    session.add(new_event)
    session.commit()
    session.close()

# --- 3. API ENDPOINTS (The Backend) ---

@server.route('/api/feeds/<device_name>/<feed_name>', methods=['POST'])
def ingest_data(device_name, feed_name):
    """
    API Route for Wemos to POST sensor data. (Spec: POST /api/feeds/<device>/<feed>...)
    """
    key_in = request.headers.get('X-Device-Key')
    data_value = request.form.get('value') or request.get_data(as_text=True) # Check form and raw body
    
    if not key_in or not data_value:
        return jsonify({"error": "Missing key or value"}), 400

    # 1. Authenticate Device
    key_valid, device = verify_device_key(device_name, key_in)
    if not key_valid:
        log_event('SECURITY', f"Failed POST: Unauthorized key for device {device_name}")
        return jsonify({"error": "Unauthorized"}), 401

    session = get_session()
    try:
        # 2. Update Device Health (Spec: Server updates last_seen)
        device.last_seen = datetime.now(timezone.utc).replace(tzinfo=None)
        device.status = 'ONLINE'
        session.merge(device)
        
        # 3. Find or Create Feed (Spec: Creates feed if missing)
        feed = session.query(Feed).filter_by(device_id=device.id, name=feed_name).first()
        if not feed:
            feed = Feed(device_id=device.id, name=feed_name)
            session.add(feed)
            session.commit()
            log_event('CONFIG', f"New feed created: {device_name}/{feed_name}", device.id)
            
        # 4. Save Data Point (Spec: Datapoints table)
        new_point = Datapoint(device_id=device.id, feed_id=feed.id, value=data_value, timestamp=datetime.now(timezone.utc).replace(tzinfo=None))
        session.add(new_point)
        session.commit()
        
        log_event('DATA', f"Data received: {feed_name}={data_value}", device.id)
        logging.info(f"DATA RECEIVED: {device_name}/{feed_name} = {data_value}")
        
        return jsonify({"status": "ok", "timestamp": new_point.timestamp.isoformat()}), 200

    except Exception as e:
        session.rollback()
        log_event('ERROR', f"Database error on ingestion: {str(e)}", device.id)
        return jsonify({"error": "Server error"}), 500
    finally:
        session.close()

@server.route('/api/get_commands', methods=['GET'])
def get_commands():
    """
    API Route for Wemos to poll for control commands. (Spec: GET/api/get_commands)
    """
    key_in = request.headers.get('X-Device-Key')
    device_name = request.args.get('device')
    
    if not key_in or not device_name:
        return jsonify({"error": "Missing device or key"}), 400

    key_valid, device = verify_device_key(device_name, key_in)
    if not key_valid:
        return jsonify({"error": "Unauthorized"}), 401

    session = get_session()
    try:
        # Find all command feeds for this device
        command_feeds = session.query(Feed).filter(
            Feed.device_id == device.id, 
            Feed.name.in_(['led', 'fan', 'humidifier']) # Feeds Wemos cares about
        ).all()
        
        # Get latest command value for each feed
        commands = {}
        for feed in command_feeds:
            # Command table stores the latest desired state written by the dashboard/rules engine
            latest_command = session.query(Command).filter_by(feed_id=feed.id).order_by(Command.id.desc()).first()
            if latest_command:
                commands[feed.name] = latest_command.latest_value
            else:
                commands[feed.name] = 0 # Default to OFF

        # Spec: Toggle values are numeric 0 or 1
        return jsonify({"commands": commands}), 200

    except Exception as e:
        session.rollback()
        log_event('ERROR', f"Command polling error: {str(e)}", device.id)
        return jsonify({"error": "Server error"}), 500
    finally:
        session.close()

app.layout = html.Main([
    html.H1("Room climate"),
    html.P("Last 60 minutes · UTC · Refreshes every 2 seconds"),
    dcc.Interval(id="refresh", interval=2000),
    dcc.Graph(id="temperature"),
    dcc.Graph(id="humidity"),
], style={"maxWidth": "1050px", "margin": "auto", "fontFamily": "sans-serif"})


@app.callback(Output("temperature", "figure"), Output("humidity", "figure"),
              Input("refresh", "n_intervals"))
def update_graph_live(_):
    figures = []
    with get_session() as session:
        for name, unit, color in [("temperature", "°C", "#c95025"),
                                  ("humidity", "% RH", "#007e85")]:
            points = (session.query(Datapoint.timestamp, Datapoint.value)
                      .join(Feed, Feed.id == Datapoint.feed_id)
                      .join(Device, Device.id == Feed.device_id)
                      .filter(Device.name == "wemos1", Feed.name == name,
                              Datapoint.timestamp >= datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1))
                      .order_by(Datapoint.timestamp).all())
            data = pd.DataFrame(points, columns=["Time", unit])
            data[unit] = pd.to_numeric(data[unit], errors="coerce")
            title = name.title() + (f" · {data[unit].iloc[-1]:.1f} {unit}" if points else " · Waiting for readings")
            fig = px.line(data, x="Time", y=unit, title=title, markers=True)
            fig.update_traces(line_color=color)
            figures.append(fig)
    return figures


def initialize(key):
    if not key:
        raise SystemExit("Set DEVICE_KEY before starting the server.")
    Base.metadata.create_all(ENGINE)
    with get_session() as session:
        device = session.query(Device).filter_by(name="wemos1").first()
        if not device:
            device = Device(name="wemos1", device_type="ESP32")
            session.add(device)
        device.hashed_key = generate_password_hash(key)
        session.commit()


if __name__ == "__main__":
    initialize(os.getenv("DEVICE_KEY"))
    server.run(host=SERVER_IP, port=SERVER_PORT, debug=False)
