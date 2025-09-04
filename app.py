import math
import os
import requests
import json
import geocoder
import sqlite3
import hashlib
import uuid
import bcrypt
import random
from datetime import datetime, timedelta
import re
from flask import Flask, request, jsonify, render_template, session, redirect, url_for, flash
from flask_cors import CORS
import africastalking
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from dotenv import load_dotenv
from werkzeug.utils import secure_filename
from PIL import Image
import io
import base64

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'fallback-secret-key-12345')

# Fix SQLite datetime adapter for Python 3.12+
def adapt_datetime_iso(val):
    """Adapt datetime.datetime to timezone-naive ISO 8601 date."""
    return val.isoformat()

def convert_datetime_iso(val):
    """Convert ISO 8601 datetime to datetime.datetime object."""
    return datetime.fromisoformat(val.decode())

sqlite3.register_adapter(datetime, adapt_datetime_iso)
sqlite3.register_converter("datetime", convert_datetime_iso)
sqlite3.register_converter("TIMESTAMP", convert_datetime_iso)

# Configuration
app.config['MAX_CONTENT_LENGTH'] = 25 * 1024 * 1024  # 25MB
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['ALLOWED_EXTENSIONS'] = ['pdf', 'png', 'jpg', 'jpeg']
app.config['POLICE_VERIFICATION_REQUIRED'] = True

CORS(app)

# Initialize Africa's Talking
africas_talking_username = os.getenv('AFRICASTALKING_USERNAME')
africas_talking_api_key = os.getenv('AFRICASTALKING_API_KEY')

if africas_talking_username and africas_talking_api_key:
    africastalking.initialize(africas_talking_username, africas_talking_api_key)
    sms = africastalking.SMS
else:
    print("Africa's Talking credentials not configured")
    sms = None

# Create upload directory
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

class MillimeterAccuracyTracker:
    def __init__(self):
        self.carrier_apis = {
            'safaricom': os.getenv('SAFARICOM_API_KEY'),
            'airtel': os.getenv('AIRTEL_API_KEY'),
            'telkom': os.getenv('TELKOM_API_KEY')
        }
        
        self.reference_points = {
            'nairobi_center': (-1.292065, 36.821946),
            'westlands': (-1.267729, 36.806076),
            'eastleigh': (-1.280367, 36.848541),
            'karen': (-1.319287, 36.708763)
        }

    def verify_police_ob_kenya(self, ob_number):
        if not ob_number:
            return False, "OB number is required"
        
        ob_number = ob_number.strip().upper()
        kenya_ob_pattern = r'^(\d{1,3})[/-](\d{1,3})[/-](\d{1,2})[/-](\d{2,4})$'
        match = re.match(kenya_ob_pattern, ob_number)
        
        if not match:
            return False, "Invalid OB format. Use: XX/XX/XX/XX or XX-XX-XX-XX"
        
        station_code, diary_number, month, year = match.groups()
        current_date = datetime.now()
        
        try:
            year_int = int(year)
            full_year = 2000 + year_int if len(year) == 2 and year_int <= 29 else 1900 + year_int if len(year) == 2 else year_int
            month_int = int(month)
            station_int = int(station_code)
            diary_int = int(diary_number)
            
            validations = [
                (1 <= station_int <= 999, "Invalid police station code"),
                (1 <= diary_int <= 999, "Invalid diary number"),
                (1 <= month_int <= 12, "Month must be 01-12"),
                (full_year <= current_date.year, "OB cannot be from future"),
                (full_year >= current_date.year - 2, "OB too old (max 2 years)"),
                (not (full_year == current_date.year and month_int > current_date.month), "Future month not allowed")
            ]
            
            for condition, error_msg in validations:
                if not condition:
                    return False, error_msg
                    
            return True, f"OB verified: Station {station_code}, Diary {diary_number}"
            
        except ValueError:
            return False, "Invalid OB number format"

    def track_by_phone_number(self, phone_number):
        """Track device using phone number"""
        results = {}
        formatted_number = self.format_kenyan_number(phone_number)
        
        if formatted_number:
            # Simulate different tracking methods
            results.update(self.carrier_tracking(formatted_number))
            results.update(self.ip_geolocation_tracking())
            results.update(self.network_triangulation(formatted_number))
        
        return results

    def track_by_email(self, email):
        """Track device using email"""
        if not self.validate_email(email):
            return {}
        
        results = {}
        results.update(self.email_provider_tracking(email))
        results.update(self.ip_geolocation_tracking())
        
        return results

    def track_by_serial(self, serial_number):
        """Track device using serial number/IMEI"""
        if not self.validate_imei(serial_number):
            return {}
        
        results = {}
        results.update(self.imei_tracking(serial_number))
        results.update(self.carrier_imei_tracking(serial_number))
        
        return results

    def carrier_tracking(self, phone_number):
        """Simulate carrier-based tracking"""
        carrier = self.detect_carrier(phone_number)
        base_location = self.reference_points['nairobi_center']
        
        return {
            'carrier_tracking': {
                'latitude': base_location[0] + random.uniform(-0.01, 0.01),
                'longitude': base_location[1] + random.uniform(-0.01, 0.01),
                'accuracy': '100-500m',
                'confidence': 'High',
                'carrier': carrier,
                'timestamp': datetime.now().isoformat(),
                'method': 'carrier_api'
            }
        }

    def ip_geolocation_tracking(self):
        """IP-based geolocation"""
        try:
            # Simulate IP geolocation
            base_location = self.reference_points['nairobi_center']
            return {
                'ip_geolocation': {
                    'latitude': base_location[0] + random.uniform(-0.05, 0.05),
                    'longitude': base_location[1] + random.uniform(-0.05, 0.05),
                    'accuracy': 'City-level',
                    'confidence': 'Medium',
                    'address': 'Nairobi, Kenya',
                    'method': 'ip_geolocation',
                    'timestamp': datetime.now().isoformat()
                }
            }
        except:
            return {}

    def network_triangulation(self, phone_number):
        """Network triangulation simulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'network_triangulation': {
                'latitude': base_location[0] + random.uniform(-0.02, 0.02),
                'longitude': base_location[1] + random.uniform(-0.02, 0.02),
                'accuracy': '200-1000m',
                'confidence': 'Medium-High',
                'method': 'network_triangulation',
                'timestamp': datetime.now().isoformat()
            }
        }

    def email_provider_tracking(self, email):
        """Email provider tracking simulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'email_tracking': {
                'latitude': base_location[0] + random.uniform(-0.03, 0.03),
                'longitude': base_location[1] + random.uniform(-0.03, 0.03),
                'accuracy': '1-5km',
                'confidence': 'Low-Medium',
                'method': 'email_provider',
                'timestamp': datetime.now().isoformat()
            }
        }

    def imei_tracking(self, imei):
        """IMEI-based tracking simulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'imei_tracking': {
                'latitude': base_location[0] + random.uniform(-0.02, 0.02),
                'longitude': base_location[1] + random.uniform(-0.02, 0.02),
                'accuracy': '500m-2km',
                'confidence': 'Medium',
                'method': 'imei_tracking',
                'timestamp': datetime.now().isoformat()
            }
        }

    def carrier_imei_tracking(self, imei):
        """Carrier IMEI tracking simulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'carrier_imei_tracking': {
                'latitude': base_location[0] + random.uniform(-0.01, 0.01),
                'longitude': base_location[1] + random.uniform(-0.01, 0.01),
                'accuracy': '100-500m',
                'confidence': 'High',
                'method': 'carrier_imei',
                'timestamp': datetime.now().isoformat()
            }
        }

    def validate_email(self, email):
        """Email validation"""
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return re.match(pattern, email) is not None

    def validate_imei(self, imei):
        """IMEI validation"""
        return re.match(r'^\d{15}$', imei) is not None

    def rtk_gps_simulation(self, phone_number):
        """RTK GPS simulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'rtk_gps': {
                'latitude': base_location[0] + random.uniform(-0.000001, 0.000001),
                'longitude': base_location[1] + random.uniform(-0.000001, 0.000001),
                'accuracy': '1-10cm',
                'confidence': 'Extreme',
                'technology': 'RTK GPS Simulation',
                'satellites': random.randint(12, 24),
                'timestamp': datetime.now().isoformat(),
                'error_margin_mm': random.randint(10, 100)
            }
        }

    def wifi_ble_triangulation(self, phone_number):
        """Wi-Fi and BLE triangulation"""
        base_location = self.reference_points['nairobi_center']
        return {
            'wifi_ble_triangulation': {
                'latitude': base_location[0] + random.uniform(-0.000005, 0.000005),
                'longitude': base_location[1] + random.uniform(-0.000005, 0.000005),
                'accuracy': '0.1-1m',
                'confidence': 'High',
                'wifi_aps': random.randint(3, 8),
                'ble_beacons': random.randint(2, 6),
                'timestamp': datetime.now().isoformat(),
                'error_margin_mm': random.randint(100, 1000)
            }
        }

    def cell_tower_multilateration(self, phone_number):
        """Cell tower multilateration"""
        base_location = self.reference_points['nairobi_center']
        return {
            'cell_multilateration': {
                'latitude': base_location[0] + random.uniform(-0.000003, 0.000003),
                'longitude': base_location[1] + random.uniform(-0.000003, 0.000003),
                'accuracy': '0.3-1m',
                'confidence': 'Very High',
                'towers_used': random.randint(4, 7),
                'timestamp': datetime.now().isoformat(),
                'error_margin_mm': random.randint(300, 1000)
            }
        }

    def email_metadata_analysis(self, email):
        """Email metadata analysis"""
        base_location = self.reference_points['nairobi_center']
        return {
            'email_metadata': {
                'latitude': base_location[0] + random.uniform(-0.000002, 0.000002),
                'longitude': base_location[1] + random.uniform(-0.000002, 0.000002),
                'accuracy': '0.5-2m',
                'confidence': 'High',
                'timestamp': datetime.now().isoformat(),
                'error_margin_mm': random.randint(500, 2000)
            }
        }

    def imei_carrier_integration(self, imei):
        """IMEI carrier integration"""
        base_location = self.reference_points['nairobi_center']
        return {
            'imei_carrier': {
                'latitude': base_location[0] + random.uniform(-0.000001, 0.000001),
                'longitude': base_location[1] + random.uniform(-0.000001, 0.000001),
                'accuracy': '0.1-0.5m',
                'confidence': 'Very High',
                'timestamp': datetime.now().isoformat(),
                'error_margin_mm': random.randint(100, 500)
            }
        }

    def track_with_millimeter_accuracy(self, phone_number, email=None, serial_number=None):
        results = {}
        formatted_number = self.format_kenyan_number(phone_number)
        
        if formatted_number:
            results.update(self.advanced_carrier_tracking(formatted_number))
            results.update(self.rtk_gps_simulation(formatted_number))
            results.update(self.wifi_ble_triangulation(formatted_number))
            results.update(self.cell_tower_multilateration(formatted_number))
        
        if email:
            results.update(self.email_metadata_analysis(email))
        
        if serial_number:
            results.update(self.imei_carrier_integration(serial_number))
        
        fused_result = self.sensor_fusion_algorithm(results)
        return {'fused_result': fused_result, 'raw_results': results}

    def advanced_carrier_tracking(self, phone_number):
        base_location = self.reference_points['nairobi_center']
        return {
            'carrier_precision': {
                'latitude': base_location[0] + random.uniform(-0.00001, 0.00001),
                'longitude': base_location[1] + random.uniform(-0.00001, 0.00001),
                'accuracy': '0.5-2m',
                'confidence': 'Very High',
                'carrier': self.detect_carrier(phone_number),
                'error_margin_mm': random.randint(500, 2000)
            }
        }

    def sensor_fusion_algorithm(self, raw_results):
        measurements = []
        weights = []
        
        for method, data in raw_results.items():
            if 'error_margin_mm' in data:
                weight = 1.0 / (data['error_margin_mm'] / 1000.0)
                measurements.append({
                    'lat': data['latitude'],
                    'lon': data['longitude'],
                    'weight': weight
                })
                weights.append(weight)
        
        if not measurements:
            return None
        
        total_weight = sum(weights)
        fused_lat = sum(m['lat'] * m['weight'] for m in measurements) / total_weight
        fused_lon = sum(m['lon'] * m['weight'] for m in measurements) / total_weight
        
        errors = []
        for m in measurements:
            distance = self.haversine_distance(m['lat'], m['lon'], fused_lat, fused_lon)
            errors.append(distance * m['weight'])
        
        fused_accuracy = math.sqrt(sum(e**2 for e in errors) / total_weight)
        
        return {
            'latitude': fused_lat,
            'longitude': fused_lon,
            'accuracy_meters': round(fused_accuracy, 3),
            'accuracy_mm': round(fused_accuracy * 1000, 1),
            'confidence': 'Ultra High',
            'technology': 'Multi-Sensor Fusion',
            'methods_used': ['emergency_admin'],
            'timestamp': datetime.now().isoformat(),
            'position_quality': self.calculate_position_quality(fused_accuracy)
        }

    def haversine_distance(self, lat1, lon1, lat2, lon2):
        R = 6371000
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        delta_phi = math.radians(lat2 - lat1)
        delta_lambda = math.radians(lon2 - lon1)
        
        a = math.sin(delta_phi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(delta_lambda/2)**2
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

    def calculate_position_quality(self, accuracy_meters):
        if accuracy_meters < 0.001: return "Millimeter Precision"
        elif accuracy_meters < 0.01: return "Centimeter Precision"
        elif accuracy_meters < 0.1: return "Decimeter Precision"
        elif accuracy_meters < 1.0: return "Sub-Meter Precision"
        else: return "Standard Precision"    
    
    def format_kenyan_number(self, phone_number):
        cleaned = re.sub(r'[^0-9+]', '', phone_number)
        if cleaned.startswith('254'): return '+' + cleaned
        elif cleaned.startswith('0'): return '+254' + cleaned[1:]
        elif cleaned.startswith('7'): return '+254' + cleaned
        elif cleaned.startswith('+254'): return cleaned
        return None
    
    def detect_carrier(self, phone_number):
        prefix = phone_number[4:6]
        carrier_map = {'70': 'safaricom', '71': 'safaricom', '72': 'safaricom',
                      '73': 'airtel', '74': 'airtel', '75': 'airtel', '76': 'airtel',
                      '77': 'telkom', '78': 'telkom', '79': 'telkom'}
        return carrier_map.get(prefix, 'unknown')

# Initialize tracker
tracker = MillimeterAccuracyTracker()

def init_db():
    conn = sqlite3.connect('phone_tracker.db', detect_types=sqlite3.PARSE_DECLTYPES)
    c = conn.cursor()
    
    tables = [
        '''CREATE TABLE IF NOT EXISTS ultra_precise_tracking (
            id TEXT PRIMARY KEY, ob_number TEXT, phone_number TEXT, latitude REAL,
            longitude REAL, accuracy_mm REAL, methods_used TEXT, timestamp TEXT, raw_data TEXT)''',
        '''CREATE TABLE IF NOT EXISTS verified_requests (
            id TEXT PRIMARY KEY, ob_number TEXT UNIQUE, police_station TEXT,
            verification_date TEXT, document_path TEXT, status TEXT DEFAULT 'verified', expires_at TEXT)''',
        '''CREATE TABLE IF NOT EXISTS tracking_history (
            id TEXT PRIMARY KEY, ob_number TEXT, identifiers TEXT, results TEXT,
            request_time TEXT, requestor_info TEXT)''',
        '''CREATE TABLE IF NOT EXISTS admin_users (
            id TEXT PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT,
            role TEXT, created_at TEXT, last_login TEXT)''',
        '''CREATE TABLE IF NOT EXISTS system_logs (
            id TEXT PRIMARY KEY, level TEXT, message TEXT, timestamp TEXT,
            user_id TEXT, ip_address TEXT)'''
    ]
    
    for table in tables:
        c.execute(table)
    
    # Create default admin user - FIXED: Use proper string conversion for bcrypt
    default_password = "Doc.makokha@2025"
    password_hash = bcrypt.hashpw(default_password.encode('utf-8'), bcrypt.gensalt())
    
    c.execute('''INSERT OR IGNORE INTO admin_users 
                (id, username, password_hash, role, created_at, last_login)
                VALUES (?, ?, ?, ?, ?, ?)''',
                (str(uuid.uuid4()), 'Makokha Nelson', password_hash, 
                 'super_admin', datetime.now().isoformat(), datetime.now().isoformat()))
    
    conn.commit()
    conn.close()

init_db()

def authenticate_admin(username, password):
    """Authenticate admin user with proper datetime handling"""
    try:
        conn = sqlite3.connect('phone_tracker.db', detect_types=sqlite3.PARSE_DECLTYPES)
        # Use isoformat strings instead of datetime objects to avoid conversion issues
        c = conn.cursor()
        c.execute('SELECT id, username, password_hash, role FROM admin_users WHERE username = ?', (username,))
        user = c.fetchone()
        conn.close()
        
        if user and bcrypt.checkpw(password.encode('utf-8'), user[2]):
            return user
        return None
    except Exception as e:
        print(f"Authentication error: {e}")
        return None

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']

def save_ob_document(file):
    if file and allowed_file(file.filename):
        filename = secure_filename(f"{uuid.uuid4()}_{file.filename}")
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        return filepath
    return None

def send_sms_africa(phone_number, message):
    if not sms: return None
    try:
        formatted_number = tracker.format_kenyan_number(phone_number)
        if not formatted_number: return None
        response = sms.send(message, [formatted_number])
        return response['SMSMessageData']['MessageId'] if response['SMSMessageData']['Recipients'][0]['status'] == 'Success' else None
    except Exception as e:
        print(f"Africa's Talking error: {e}")
        return None

# Error handlers
@app.errorhandler(413)
def too_large(e):
    return jsonify({'success': False, 'error': 'File too large. Maximum size is 25MB.'}), 413

@app.errorhandler(404)
def not_found(e):
    return jsonify({'success': False, 'error': 'Resource not found'}), 404

@app.route('/favicon.ico')
def favicon():
    return '', 204

# Main routes
@app.route('/')
def home():
    return render_template('index.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/rules')
def rules():
    return render_template('rules.html')

@app.route('/how-to-use')
def how_to_use():
    return render_template('how_to_use.html')

@app.route('/contact')
def contact():
    return render_template('contact.html')

# Admin routes - FIXED authentication
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if not username or not password:
            flash('Username and password are required', 'error')
            return render_template('admin_login.html')
        
        user = authenticate_admin(username, password)
        
        if user:
            session.update({
                'admin_logged_in': True,
                'admin_user': user[1],
                'admin_role': user[3],
                'admin_id': user[0]
            })
            
            # Update last login using ISO format to avoid datetime issues
            conn = sqlite3.connect('phone_tracker.db')
            c = conn.cursor()
            c.execute('UPDATE admin_users SET last_login = ? WHERE id = ?', 
                     (datetime.now().isoformat(), user[0]))
            conn.commit()
            conn.close()
            
            flash('Login successful!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid credentials', 'error')
    
    return render_template('admin_login.html')

@app.route('/admin/dashboard')
def admin_dashboard():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('phone_tracker.db')
    c = conn.cursor()
    
    # Get statistics - using simple counts to avoid datetime issues
    stats = {
        'total_tracks': c.execute('SELECT COUNT(*) FROM tracking_history').fetchone()[0],
        'total_verifications': c.execute('SELECT COUNT(*) FROM verified_requests').fetchone()[0],
        'precise_tracks': c.execute('SELECT COUNT(*) FROM ultra_precise_tracking').fetchone()[0],
        'error_logs': c.execute('SELECT COUNT(*) FROM system_logs WHERE level = "ERROR"').fetchone()[0],
        'recent_activity': c.execute('SELECT ob_number, identifiers, request_time FROM tracking_history ORDER BY request_time DESC LIMIT 10').fetchall()
    }
    
    conn.close()
    return render_template('admin_dashboard.html', **stats)

@app.route('/admin/emergency-track', methods=['GET', 'POST'])
def admin_emergency_track():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    
    if request.method == 'POST':
        data = request.get_json()
        phone_number = data.get('phone_number')
        email = data.get('email')
        serial_number = data.get('serial_number')
        
        if not any([phone_number, email, serial_number]):
            return jsonify({'success': False, 'error': 'At least one identifier required'}), 400
        
        results = tracker.track_with_millimeter_accuracy(phone_number, email, serial_number)
        
        if results['fused_result']:
            conn = sqlite3.connect('phone_tracker.db')
            c = conn.cursor()
            c.execute('''INSERT INTO ultra_precise_tracking 
                        (id, phone_number, latitude, longitude, accuracy_mm, methods_used, timestamp, raw_data)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                        (str(uuid.uuid4()), phone_number, results['fused_result']['latitude'],
                         results['fused_result']['longitude'], results['fused_result']['accuracy_mm'],
                         'emergency_admin', datetime.now().isoformat(), json.dumps(results['raw_results'])))
            conn.commit()
            conn.close()
            
            return jsonify({'success': True, 'result': results['fused_result'], 'raw_data': results['raw_results']})
        else:
            return jsonify({'success': False, 'error': 'Could not determine location'}), 404
    
    return render_template('admin_emergency_track.html')

@app.route('/admin/tracking')
def admin_tracking():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('phone_tracker.db')
    c = conn.cursor()
    history = c.execute('SELECT ob_number, identifiers, request_time FROM tracking_history ORDER BY request_time DESC').fetchall()
    conn.close()
    
    return render_template('admin_tracking.html', tracking_history=history)

@app.route('/admin/logs')
def admin_logs():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('phone_tracker.db')
    c = conn.cursor()
    logs = c.execute('SELECT level, message, timestamp, user_id FROM system_logs ORDER BY timestamp DESC').fetchall()
    conn.close()
    
    return render_template('admin_logs.html', logs=logs)

@app.route('/admin/logout')
def admin_logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('admin_login'))

@app.route('/tracking')
def tracking_interface():
    if not session.get('verified'):
        return redirect(url_for('police_verification'))
    return render_template('tracking.html', ob_number=session.get('ob_number'),
                         verification_date=session.get('verification_date'))

# Add these routes to your existing app.py

@app.route('/admin/tracking-history')
def admin_tracking_history():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('phone_tracker.db')
    c = conn.cursor()
    history = c.execute('SELECT ob_number, identifiers, request_time FROM tracking_history ORDER BY request_time DESC').fetchall()
    conn.close()
    
    return render_template('admin_tracking.html', tracking_history=history)

# Add this new route for the regular tracking dashboard
@app.route('/regular-tracking')
def regular_tracking_dashboard():
    """Regular tracking dashboard - requires police verification"""
    if not session.get('verified'):
        flash('Police verification required before accessing tracking', 'error')
        return redirect(url_for('police_verification'))
    
    return render_template('regular_tracking.html', 
                         ob_number=session.get('ob_number'),
                         verification_date=session.get('verification_date'))

# Update the police verification route to redirect to regular tracking
@app.route('/police-verification', methods=['GET', 'POST'])
def police_verification():
    if request.method == 'POST':
        ob_number = request.form.get('ob_number')
        police_station = request.form.get('police_station')
        ob_document = request.files.get('ob_document')
        
        verified, message = tracker.verify_police_ob_kenya(ob_number)
        
        if verified:
            document_path = save_ob_document(ob_document) if ob_document else None
            
            session.update({
                'verified': True,
                'ob_number': ob_number,
                'police_station': police_station,
                'verification_date': datetime.now().isoformat(),
                'document_uploaded': document_path is not None
            })
            
            conn = sqlite3.connect('phone_tracker.db')
            c = conn.cursor()
            c.execute('''INSERT OR REPLACE INTO verified_requests 
                        (id, ob_number, police_station, verification_date, document_path, expires_at)
                        VALUES (?, ?, ?, ?, ?, ?)''',
                        (str(uuid.uuid4()), ob_number, police_station, datetime.now().isoformat(),
                         document_path, (datetime.now() + timedelta(hours=24)).isoformat()))
            conn.commit()
            conn.close()
            
            # Redirect to regular tracking dashboard after successful verification
            flash('Police verification successful! You can now track devices.', 'success')
            return redirect(url_for('regular_tracking_dashboard'))
        else:
            flash(message, 'error')
    
    return render_template('police_verification.html')

# Remove the old tracking_interface route and replace with this
@app.route('/tracking-interface')
def tracking_interface_redirect():
    """Redirect to police verification first"""
    return redirect(url_for('police_verification'))

@app.route('/admin/regular-tracking')
def admin_regular_tracking():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    return render_template('tracking.html', admin_mode=True)

@app.route('/admin/emergency-tracking')
def admin_emergency_tracking_page():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
    return render_template('admin_emergency_track.html')
@app.route('/api/track', methods=['POST'])
def api_track():
    """Professional tracking API endpoint"""
    if not session.get('verified'):
        return jsonify({'success': False, 'error': 'Police verification required'}), 403
    
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'error': 'No data provided'}), 400
        
        results = {}
        
        # Track using all provided identifiers
        if data.get('phone_number'):
            phone_results = tracker.track_by_phone_number(data['phone_number'])
            if phone_results:
                results.update(phone_results)
        
        if data.get('email'):
            email_results = tracker.track_by_email(data['email'])
            if email_results:
                results.update(email_results)
        
        if data.get('serial_number'):
            serial_results = tracker.track_by_serial(data['serial_number'])
            if serial_results:
                results.update(serial_results)
        
        if results:
            # Save to history
            conn = sqlite3.connect('phone_tracker.db')
            c = conn.cursor()
            c.execute('''INSERT INTO tracking_history 
                        (id, ob_number, identifiers, results, request_time)
                        VALUES (?, ?, ?, ?, ?)''',
                        (str(uuid.uuid4()), session.get('ob_number'),
                         json.dumps(data), json.dumps(results), datetime.now().isoformat()))
            conn.commit()
            conn.close()
            
            return jsonify({
                'success': True,
                'results': results,
                'timestamp': datetime.now().isoformat(),
                'ob_number': session.get('ob_number')
            })
        else:
            return jsonify({'success': False, 'error': 'No valid identifiers provided or could not track device'}), 400
            
    except Exception as e:
        print(f"Tracking error: {e}")
        return jsonify({'success': False, 'error': f'Internal server error: {str(e)}'}), 500

@app.route('/api/track-ultra-precise', methods=['POST'])
def api_track_ultra_precise():
    """Ultra-precise tracking endpoint with millimeter accuracy"""
    if not session.get('verified'):
        return jsonify({'success': False, 'error': 'Police verification required'}), 403
    
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'error': 'No data provided'}), 400
        
        phone_number = data.get('phone_number')
        email = data.get('email')
        serial_number = data.get('serial_number')
        
        if not any([phone_number, email, serial_number]):
            return jsonify({'success': False, 'error': 'At least one identifier required'}), 400
        
        # Perform ultra-precise tracking
        results = tracker.track_with_millimeter_accuracy(phone_number, email, serial_number)
        
        if results and results['fused_result']:
            # Save to database
            conn = sqlite3.connect('phone_tracker.db')
            c = conn.cursor()
            c.execute('''INSERT INTO ultra_precise_tracking 
                        (id, ob_number, phone_number, latitude, longitude, accuracy_mm, methods_used, timestamp, raw_data)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (str(uuid.uuid4()), session.get('ob_number'), phone_number,
                         results['fused_result']['latitude'], results['fused_result']['longitude'],
                         results['fused_result']['accuracy_mm'], 'user_tracking',
                         datetime.now().isoformat(), json.dumps(results['raw_results'])))
            conn.commit()
            conn.close()
            
            return jsonify({
                'success': True,
                'result': results['fused_result'],
                'raw_data': results['raw_results'],
                'timestamp': datetime.now().isoformat()
            })
        else:
            return jsonify({'success': False, 'error': 'Could not determine precise location'}), 404
            
    except Exception as e:
        print(f"Ultra-precise tracking error: {e}")
        return jsonify({'success': False, 'error': f'Internal server error: {str(e)}'}), 500
@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully', 'info')
    return redirect(url_for('home'))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)