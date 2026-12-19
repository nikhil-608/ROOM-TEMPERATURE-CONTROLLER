#!/usr/bin/env python3
"""
PyQt5 GUI Dashboard for Wemos Cloud Climate Controller

Features:
- Login using users table from wemosdb.sqlite
- Two side-by-side time-series graphs:
    Left: Temperature vs Time
    Right: Humidity vs Time
- Manual override controls (Fan, Humidifier)
- Event log viewer
- Auto refresh every 1 second (real-time sliding window)
"""

import sys
import logging
from datetime import datetime, timedelta
from functools import partial

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QPushButton, QComboBox, QCheckBox, QGroupBox, QFormLayout, QLineEdit,
    QMessageBox, QSpinBox, QListWidget, QListWidgetItem, QFrame, QDialog
)
from PyQt5.QtCore import QTimer, Qt

# Matplotlib
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.dates as mdates

import pandas as pd

# DB models
from database_setup import ENGINE, Base, User, Device, Feed, Datapoint, Command, Event
from sqlalchemy.orm import sessionmaker
from werkzeug.security import check_password_hash

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
DBSession = sessionmaker(bind=ENGINE)

def get_session():
    return DBSession()

# ---------------- Helper DB Functions ----------------

def get_devices():
    s = get_session()
    devices = s.query(Device).order_by(Device.name.asc()).all()
    s.close()
    return devices

def device_status_text(last_seen):
    if not last_seen:
        return "OFFLINE"
    delta = (datetime.utcnow() - last_seen).total_seconds()
    if delta < 60:
        return "ONLINE"
    elif delta < 300:
        return "DEGRADED"
    else:
        return "OFFLINE"

def get_feed_timeseries(device, feed_name, hours=1):
    s = get_session()
    feed = s.query(Feed).filter_by(device_id=device.id, name=feed_name).first()
    if not feed:
        s.close()
        return pd.DataFrame(columns=['timestamp', 'value'])
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    rows = s.query(Datapoint).filter(
        Datapoint.feed_id==feed.id,
        Datapoint.timestamp >= cutoff
    ).order_by(Datapoint.timestamp.asc()).all()
    s.close()
    data = []
    for r in rows:
        try:
            v = float(r.value)
        except Exception:
            continue
        data.append({'timestamp': r.timestamp, 'value': v})
    if not data:
        return pd.DataFrame(columns=['timestamp', 'value'])
    df = pd.DataFrame(data)
    return df

def write_command(device, feed_name, value):
    s = get_session()
    feed = s.query(Feed).filter_by(device_id=device.id, name=feed_name).first()
    if not feed:
        feed = Feed(device_id=device.id, name=feed_name)
        s.add(feed)
        s.commit()
    cmd = Command(device_id=device.id, feed_id=feed.id, latest_value=value)
    s.add(cmd)
    evt = Event(device_id=device.id, type='CONTROL',
                message=f"GUI Command: {feed_name}={value}", timestamp=datetime.utcnow())
    s.add(evt)
    s.commit()
    s.close()

def get_recent_events(device=None, limit=50):
    s = get_session()
    q = s.query(Event).order_by(Event.timestamp.desc())
    if device:
        q = q.filter(Event.device_id==device.id)
    rows = q.limit(limit).all()
    s.close()
    return rows

# ---------------- GUI Classes ----------------

class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Login - IoT Dashboard")
        self.setFixedSize(340, 160)
        layout = QVBoxLayout()
        form = QFormLayout()
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        form.addRow("Username:", self.username)
        form.addRow("Password:", self.password)
        layout.addLayout(form)
        btn_layout = QHBoxLayout()
        self.login_btn = QPushButton("Login")
        self.cancel_btn = QPushButton("Cancel")
        btn_layout.addWidget(self.login_btn)
        btn_layout.addWidget(self.cancel_btn)
        layout.addLayout(btn_layout)
        self.setLayout(layout)
        self.login_btn.clicked.connect(self.try_login)
        self.cancel_btn.clicked.connect(self.reject)
        self.authenticated_user = None

    def try_login(self):
        u = self.username.text().strip()
        p = self.password.text().strip()
        if not u or not p:
            QMessageBox.warning(self, "Missing", "Please enter username and password.")
            return
        s = get_session()
        try:
            dbu = s.query(User).filter_by(username=u).first()
        finally:
            s.close()
        if dbu and check_password_hash(dbu.hashed_password, p):
            self.authenticated_user = dbu
            self.accept()
        else:
            QMessageBox.warning(self, "Failed", "Invalid username or password.")

class MainWindow(QMainWindow):
    def __init__(self, user):
        super().__init__()
        self.user = user
        self.setWindowTitle("Wemos Cloud Climate Dashboard")
        self.resize(1200, 720)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout()
        central.setLayout(main_layout)

        # --- Top Controls ---
        top = QHBoxLayout()
        self.device_combo = QComboBox()
        self.refresh_btn = QPushButton("Refresh Devices")
        self.status_label = QLabel("Device: - | Status: -")
        top.addWidget(QLabel("Device:"))
        top.addWidget(self.device_combo)
        top.addWidget(self.refresh_btn)
        top.addStretch()
        top.addWidget(self.status_label)
        main_layout.addLayout(top)

        # --- Readouts ---
        info = QHBoxLayout()
        self.temp_label = QLabel("-- °C")
        self.hum_label = QLabel("-- %")
        self.last_label = QLabel("Last update: -")
        for lbl in (self.temp_label, self.hum_label, self.last_label):
            lbl.setStyleSheet("font-size:18px;")
        info.addWidget(QLabel("Temperature:"))
        info.addWidget(self.temp_label)
        info.addSpacing(20)
        info.addWidget(QLabel("Humidity:"))
        info.addWidget(self.hum_label)
        info.addStretch()
        info.addWidget(self.last_label)
        main_layout.addLayout(info)

        # --- Graphs ---
        self.figure = Figure(figsize=(10,4))
        self.canvas = FigureCanvas(self.figure)
        # two subplots side-by-side
        self.ax_temp = self.figure.add_subplot(121)
        self.ax_hum = self.figure.add_subplot(122)

        # titles and persistent line objects
        self.ax_temp.set_title("Temperature")
        self.ax_hum.set_title("Humidity")

        # persistent empty lines for smooth updates
        self.line_temp, = self.ax_temp.plot([], [], linewidth=2)
        self.line_hum, = self.ax_hum.plot([], [], linewidth=2)

        # date formatters
        self.date_formatter = mdates.DateFormatter('%H:%M:%S')
        self.ax_temp.xaxis.set_major_formatter(self.date_formatter)
        self.ax_hum.xaxis.set_major_formatter(self.date_formatter)

        # grid
        self.ax_temp.grid(True, linestyle="--", alpha=0.4)
        self.ax_hum.grid(True, linestyle="--", alpha=0.4)

        main_layout.addWidget(self.canvas)

        # --- Manual Controls ---
        ctrl_group = QGroupBox("Manual Controls")
        ctrl_layout = QHBoxLayout()
        ctrl_group.setLayout(ctrl_layout)
        self.manual_mode_chk = QCheckBox("Manual Mode (enable controls)")
        self.manual_mode_chk.setChecked(False)

        self.fan_btn = QPushButton("Fan: OFF"); self.fan_btn.setCheckable(True)
        self.hum_btn = QPushButton("Humidifier: OFF"); self.hum_btn.setCheckable(True)
        self.apply_btn = QPushButton("Apply")

        # start disabled until manual mode enabled
        self.fan_btn.setEnabled(False)
        self.hum_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)

        ctrl_layout.addWidget(self.manual_mode_chk)
        ctrl_layout.addWidget(self.fan_btn)
        ctrl_layout.addWidget(self.hum_btn)
        ctrl_layout.addWidget(self.apply_btn)
        main_layout.addWidget(ctrl_group)

        # --- Event Log ---
        ev_group = QGroupBox("Event Log (Recent)")
        ev_layout = QVBoxLayout()
        ev_group.setLayout(ev_layout)
        self.event_list = QListWidget()
        ev_layout.addWidget(self.event_list)
        main_layout.addWidget(ev_group)

        # --- Connections ---
        self.refresh_btn.clicked.connect(self.populate_devices)
        self.device_combo.currentIndexChanged.connect(self.update_all)
        self.apply_btn.clicked.connect(self.apply_commands)

        self.manual_mode_chk.stateChanged.connect(self.on_manual_mode_changed)
        self.fan_btn.clicked.connect(partial(self.on_toggle_clicked, 'fan', self.fan_btn))
        self.hum_btn.clicked.connect(partial(self.on_toggle_clicked, 'humidifier', self.hum_btn))

        # timer: 1 second for near real-time updates
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.update_all)
        self.timer.start()

        # initial population
        self.populate_devices()

    def populate_devices(self):
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        devs = get_devices()
        if not devs:
            QMessageBox.information(self, "No Devices", "No devices found.")
        for d in devs:
            self.device_combo.addItem(d.name, d.id)
        self.device_combo.blockSignals(False)
        if self.device_combo.count() > 0:
            self.device_combo.setCurrentIndex(0)
        self.update_all()

    def update_all(self):
        if self.device_combo.currentIndex() < 0:
            return
        name = self.device_combo.currentText()
        session = get_session()
        device = session.query(Device).filter_by(name=name).first()
        session.close()
        if not device:
            return
        # status & last seen
        status = device_status_text(device.last_seen)
        last_seen_str = device.last_seen.strftime('%Y-%m-%d %H:%M:%S') if device.last_seen else "Never"
        self.status_label.setText(f"Device: {name} ({device.device_type}) | Status: {status} | Last seen (UTC): {last_seen_str}")

        # latest numeric readouts
        # get latest datapoints using helper (reads DB)
        temp_df = get_feed_timeseries(device, 'temperature', hours=0.1)  # last 6 minutes
        hum_df = get_feed_timeseries(device, 'humidity', hours=0.1)
        # update numeric labels from the most recent value if available
        if not temp_df.empty:
            latest_t = temp_df.iloc[-1]
            self.temp_label.setText(f"{latest_t['value']} °C")
        else:
            self.temp_label.setText("-- °C")
        if not hum_df.empty:
            latest_h = hum_df.iloc[-1]
            self.hum_label.setText(f"{latest_h['value']} %")
        else:
            self.hum_label.setText("-- %")

        # last update timestamp (use max of both feeds)
        last_ts = None
        if not temp_df.empty:
            last_ts = temp_df['timestamp'].max()
        if not hum_df.empty:
            if last_ts is None or hum_df['timestamp'].max() > last_ts:
                last_ts = hum_df['timestamp'].max()
        if last_ts is not None:
            try:
                last_ts_str = pd.to_datetime(last_ts).strftime('%Y-%m-%d %H:%M:%S')
            except Exception:
                last_ts_str = str(last_ts)
            self.last_label.setText(f"Last update (UTC): {last_ts_str}")
        else:
            self.last_label.setText("Last update: -")

        # graphs & events & command state
        self.update_graphs(device)
        self.update_events(device)
        self.refresh_data()

    def update_graphs(self, d):
        # sliding window (minutes)
        window_minutes = 5.0

        # fetch recent data
        df_t = get_feed_timeseries(d, 'temperature', hours=max(0.1, window_minutes/60.0))
        df_h = get_feed_timeseries(d, 'humidity', hours=max(0.1, window_minutes/60.0))

        # Temperature line update
        if not df_t.empty:
            x_t = pd.to_datetime(df_t['timestamp'])
            y_t = df_t['value'].values
            x_t_num = mdates.date2num(x_t)
            self.line_temp.set_data(x_t_num, y_t)
            self.ax_temp.relim()
            self.ax_temp.autoscale_view(True, True, True)
        else:
            self.line_temp.set_data([], [])
            self.ax_temp.relim()
            self.ax_temp.autoscale_view(True, True, True)

        # Humidity line update
        if not df_h.empty:
            x_h = pd.to_datetime(df_h['timestamp'])
            y_h = df_h['value'].values
            x_h_num = mdates.date2num(x_h)
            self.line_hum.set_data(x_h_num, y_h)
            self.ax_hum.relim()
            self.ax_hum.autoscale_view(True, True, True)
        else:
            self.line_hum.set_data([], [])
            self.ax_hum.relim()
            self.ax_hum.autoscale_view(True, True, True)

        # set x-limits to trailing window
        now = mdates.date2num(datetime.utcnow())
        left = now - (window_minutes / 60.0 / 24.0)
        right = now
        self.ax_temp.set_xlim(left, right)
        self.ax_hum.set_xlim(left, right)

        # y-limits padding for nicer visuals
        try:
            if not df_t.empty:
                ymin, ymax = float(min(y_t)), float(max(y_t))
                pad = max(0.5, (ymax - ymin) * 0.1)
                self.ax_temp.set_ylim(ymin - pad, ymax + pad)
        except Exception:
            pass
        try:
            if not df_h.empty:
                ymin, ymax = float(min(y_h)), float(max(y_h))
                pad = max(0.5, (ymax - ymin) * 0.05)
                self.ax_hum.set_ylim(ymin - pad, ymax + pad)
        except Exception:
            pass

        self.figure.autofmt_xdate()
        self.canvas.draw_idle()

    def update_events(self, d):
        self.event_list.clear()
        for e in get_recent_events(d):
            ts = e.timestamp.strftime('%Y-%m-%d %H:%M:%S')
            self.event_list.addItem(f"{ts} | {e.type} | {e.message}")

    # ---------------- Controls & command sync ----------------

    def refresh_data(self):
        """Read latest command values from DB and update toggle buttons/text."""
        if self.device_combo.currentIndex() < 0:
            return
        dev_name = self.device_combo.currentText()
        session = get_session()
        device = session.query(Device).filter_by(name=dev_name).first()
        if not device:
            session.close()
            return

        for feed_name, btn in (('fan', self.fan_btn), ('humidifier', self.hum_btn)):
            feed = session.query(Feed).filter_by(device_id=device.id, name=feed_name).first()
            if feed:
                cmd = session.query(Command).filter_by(feed_id=feed.id).order_by(Command.id.desc()).first()
                if cmd:
                    val = cmd.latest_value
                    btn.setChecked(bool(val))
                    base_label = btn.text().split(':')[0]
                    btn.setText(f"{base_label}: {'ON' if val else 'OFF'}")
                else:
                    btn.setChecked(False)
                    base_label = btn.text().split(':')[0]
                    btn.setText(f"{base_label}: OFF")
            else:
                btn.setChecked(False)
                base_label = btn.text().split(':')[0]
                btn.setText(f"{base_label}: OFF")
        session.close()

    def on_toggle_clicked(self, feed_name, btn):
        state = btn.isChecked()
        base_label = btn.text().split(':')[0]
        btn.setText(f"{base_label}: {'ON' if state else 'OFF'}")

    def on_manual_mode_changed(self, state):
        enabled = state == Qt.Checked
        for btn in (self.fan_btn, self.hum_btn):
            btn.setEnabled(enabled)
        self.apply_btn.setEnabled(enabled)
        if not enabled:
            # when manual disabled, refresh to show DB/auto-state
            self.refresh_data()

    def apply_commands(self):
        if self.device_combo.currentIndex() < 0:
            QMessageBox.warning(self, "No Device", "Select a device first.")
            return
        session = get_session()
        device = session.query(Device).filter_by(name=self.device_combo.currentText()).first()
        session.close()
        if not device:
            QMessageBox.warning(self, "Device Missing", "Selected device not found in DB.")
            return

        for feed, btn in (('fan', self.fan_btn), ('humidifier', self.hum_btn)):
            val = 1 if btn.isChecked() else 0
            write_command(device, feed, val)

        QMessageBox.information(self, "Applied", "Manual commands written to database.")
        self.update_events(device)
        self.refresh_data()

# ---------------- Main ----------------

if __name__ == "__main__":
    app = QApplication(sys.argv)
    login = LoginDialog()
    if login.exec_() != QDialog.Accepted:
        print("Login cancelled. Exiting.")
        sys.exit(0)
    user = login.authenticated_user
    main = MainWindow(user)
    main.show()
    sys.exit(app.exec_())
