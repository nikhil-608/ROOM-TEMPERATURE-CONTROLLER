#!/usr/bin/env python3

from datetime import datetime
# Note: Ensure you installed all necessary libraries (sqlalchemy, Werkzeug)
from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, Text
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from werkzeug.security import generate_password_hash 

# --- 1. SET UP BASE AND ENGINE ---
Base = declarative_base()
ENGINE = create_engine('sqlite:///wemosdb.sqlite')

# --- 2. DEFINE DATABASE TABLES (Based on Spec Sections 6, 7, 11) ---

class User(Base):
    """Stores user accounts for dashboard login (Werkzeug-hashed)."""
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    username = Column(String(50), nullable=False, unique=True)
    hashed_password = Column(String(255), nullable=False)

class Device(Base):
    """Stores device identity, status, and authentication keys."""
    __tablename__ = 'devices'
    id = Column(Integer, primary_key=True)
    name = Column(String(50), nullable=False, unique=True) # e.g., 'wemos1'
    device_type = Column(String(50), default='Wemos D1')
    hashed_key = Column(String(255), nullable=False) # Stores hashed DEVICE_KEY
    
    # Health and Status
    last_seen = Column(DateTime, default=datetime.utcnow)
    status = Column(String(20), default='OFFLINE') # ONLINE / DEGRADED / OFFLINE

class Feed(Base):
    """Defines channels for data/commands."""
    __tablename__ = 'feeds'
    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey('devices.id'))
    name = Column(String(50), nullable=False) # e.g., 'temperature', 'led'

class Datapoint(Base):
    """Stores the historical sensor readings (Datapoints)."""
    __tablename__ = 'datapoints'
    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey('devices.id'))
    feed_id = Column(Integer, ForeignKey('feeds.id')) 
    value = Column(String(50))
    timestamp = Column(DateTime, default=datetime.utcnow)

class Command(Base):
    """Stores the latest state of a control feed for the Wemos to poll."""
    __tablename__ = 'commands'
    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey('devices.id'))
    feed_id = Column(Integer, ForeignKey('feeds.id'))
    latest_value = Column(Integer, default=0) # Toggles write numeric 0/1

class Event(Base):
    """Timeline / Event Log of device events, alerts, and rule triggers."""
    __tablename__ = 'events'
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=datetime.utcnow)
    device_id = Column(Integer, ForeignKey('devices.id'), nullable=True)
    type = Column(String(50)) # ALERT, LOG, UP, DOWN, RULE_TRIGGER
    message = Column(Text, nullable=False)

# --- 3. CREATE DATABASE & TABLES AND INITIALIZE USER ---
if __name__ == '__main__':
    # Set up the session
    DBSession = sessionmaker(bind=ENGINE)
    session = DBSession()
    
    # Create tables in the wemosdb.sqlite file
    Base.metadata.create_all(ENGINE) 
    
    from getpass import getpass
    if not session.query(User).filter_by(username="admin").first():
        password = getpass("Desktop admin password (Enter to skip): ")
        if password:
            session.add(User(username="admin", hashed_password=generate_password_hash(password)))
            session.commit()
    session.close()
