from flask import Flask, render_template, request, jsonify, redirect, url_for, make_response, session # type: ignore
from pymongo import MongoClient # type: ignore
from datetime import datetime
import requests # type: ignore
import os
import uuid
import secrets
import random
import smtplib
from email.mime.text import MIMEText
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash # type: ignore
from dotenv import load_dotenv # type: ignore

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", os.urandom(24))

@app.before_request
def ensure_session():
    if 'session_id' not in session:
        session['session_id'] = str(uuid.uuid4())
    if 'search_count' not in session:
        session['search_count'] = 0


# -----------------------------
# MongoDB Atlas Connection
# -----------------------------
MONGO_URI = os.getenv(
    "MONGO_URI",
    "mongodb+srv://Abhinay:Abhi%409821@cluster0.plrzekf.mongodb.net/airquality?retryWrites=true&w=majority"
)

try:
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command('ping')   # test connection at startup
    db = client["airquality"]
    searches_col = db["searches"]
    users_col = db["users"]
    print("✅ MongoDB connected successfully")
except Exception as e:
    print(f"❌ MongoDB connection failed: {e}")
    searches_col = None
    users_col = None

# -----------------------------
# OpenWeather API
# -----------------------------
OWM_API_KEY = os.getenv("OWM_API_KEY", "bc82f0921fcb2c351cd4e5f8f89013ac")

OWM_GEO_URL      = "http://api.openweathermap.org/geo/1.0/direct"
OWM_AQI_URL      = "http://api.openweathermap.org/data/2.5/air_pollution"
OWM_WEATHER_URL  = "http://api.openweathermap.org/data/2.5/weather"
OWM_FORECAST_URL = "http://api.openweathermap.org/data/2.5/air_pollution/forecast"

# -----------------------------
# Accurate US EPA AQI Calculation
# -----------------------------
def calculate_epa_aqi(pm25, pm10):
    def aqi_from_bp(c, bp_list):
        for c_low, c_high, i_low, i_high in bp_list:
            if c_low <= c <= c_high:
                return round(((i_high - i_low) / (c_high - c_low)) * (c - c_low) + i_low)
        if bp_list and c > bp_list[-1][1]:
            c_low, c_high, i_low, i_high = bp_list[-1]
            return round(((i_high - i_low) / (c_high - c_low)) * (c - c_low) + i_low)
        return 0

    pm25_bp = [
        (0.0, 12.0, 0, 50),
        (12.1, 35.4, 51, 100),
        (35.5, 55.4, 101, 150),
        (55.5, 150.4, 151, 200),
        (150.5, 250.4, 201, 300),
        (250.5, 350.4, 301, 400),
        (350.5, 500.4, 401, 500)
    ]
    
    pm10_bp = [
        (0, 54, 0, 50),
        (55, 154, 51, 100),
        (155, 254, 101, 150),
        (255, 354, 151, 200),
        (355, 424, 201, 300),
        (425, 504, 301, 400),
        (505, 604, 401, 500)
    ]

    return max(aqi_from_bp(pm25, pm25_bp), aqi_from_bp(pm10, pm10_bp))

def get_aqi_category_info(aqi_value):
    if aqi_value <= 50:
        return {"label": "Good", "color": "#00e400", "emoji": "😊", "description": "Air quality is satisfactory. Enjoy outdoor activities freely."}
    elif aqi_value <= 100:
        return {"label": "Moderate", "color": "#ffff00", "emoji": "🙂", "description": "Acceptable air quality. Unusually sensitive people should consider reducing prolonged outdoor exertion."}
    elif aqi_value <= 150:
        return {"label": "Unhealthy for Sensitive Groups", "color": "#ff7e00", "emoji": "😐", "description": "Sensitive groups may experience health effects. Consider reducing prolonged activity."}
    elif aqi_value <= 200:
        return {"label": "Unhealthy", "color": "#ff0000", "emoji": "😷", "description": "Everyone may experience health effects. Avoid prolonged outdoor activities. Wear a mask."}
    elif aqi_value <= 300:
        return {"label": "Very Unhealthy", "color": "#8f3f97", "emoji": "🚨", "description": "Health alert! Everyone may experience serious health effects. Stay indoors."}
    else:
        return {"label": "Hazardous", "color": "#7e0023", "emoji": "☠️", "description": "Health warning of emergency conditions. The entire population is more likely to be affected."}

# -----------------------------
# Helper Functions
# -----------------------------
def get_coords(city):
    # Try Nominatim (OpenStreetMap) first for highly accurate global village/district coverage
    try:
        headers = {"User-Agent": "AirPulse/1.0"}
        r = requests.get("https://nominatim.openstreetmap.org/search",
            params={"q": city, "format": "json", "limit": 1, "addressdetails": 1}, headers=headers, timeout=5)
        data = r.json()
        if data and len(data) > 0:
            lat = float(data[0]["lat"])
            lon = float(data[0]["lon"])
            name = data[0].get("name", city)
            
            address = data[0].get("address", {})
            country = address.get("country", "")
            state = address.get("state", "")
            district = address.get("state_district", address.get("county", ""))
            
            # extract country from display_name if possible like "Village, County, Country"
            if not country:
                display_name = data[0].get("display_name", "")
                if display_name:
                    parts = [p.strip() for p in display_name.split(",")]
                    if parts:
                        country = parts[-1] 
                        if not data[0].get("name"):
                            name = parts[0]
            
            # Sometimes Nominatim gives the name as the exact building, 
            # let's try to extract city/town/village if possible for cleaner UI
            if "city" in address: name = address["city"]
            elif "town" in address: name = address["town"]
            elif "village" in address: name = address["village"]
            elif "suburb" in address: name = address["suburb"]
            elif "locality" in address: name = address["locality"]

            # Filter out overly specific districts that are just local administrations
            if district and ("mandal" in district.lower() or district == name):
                # if the district is just the town + "mandal", clear it
                district = ""

            return lat, lon, name, country, state, district
    except:
        pass

    # Fallback to OpenWeatherMap
    try:
        r = requests.get(OWM_GEO_URL,
            params={"q": city, "limit": 1, "appid": OWM_API_KEY}, timeout=5)
        data = r.json()
        if data and len(data) > 0:
            return data[0]["lat"], data[0]["lon"], data[0]["name"], data[0].get("country", ""), data[0].get("state", ""), ""
    except:
        pass

    return None, None, None, None, None, None

def get_aqi_data(lat, lon):
    try:
        r = requests.get(OWM_AQI_URL,
            params={"lat": lat, "lon": lon, "appid": OWM_API_KEY}, timeout=5)
        return r.json()
    except:
        return None

def get_forecast_data(lat, lon):
    try:
        r = requests.get(OWM_FORECAST_URL,
            params={"lat": lat, "lon": lon, "appid": OWM_API_KEY}, timeout=5)
        return r.json()
    except:
        return None

def get_weather_data(lat, lon):
    try:
        r = requests.get(OWM_WEATHER_URL,
            params={"lat": lat, "lon": lon, "appid": OWM_API_KEY, "units": "metric"}, timeout=5)
        return r.json()
    except:
        return None

def build_city_data(city=None, lat=None, lon=None):
    name = city
    country = ""
    state = ""
    district = ""
    
    if city and not (lat and lon):
        lat, lon, name, country, state, district = get_coords(city)
        if lat is None:
            return None

    if lat and lon:
        # Try Nominatim reverse for highly accurate details
        try:
            headers = {"User-Agent": "AirPulse/1.0"}
            r = requests.get("https://nominatim.openstreetmap.org/reverse",
                params={"lat": lat, "lon": lon, "format": "json", "addressdetails": 1, "zoom": 12}, headers=headers, timeout=5)
            d = r.json()
            if "address" in d:
                address = d["address"]
                if not name or name == city:
                    name = address.get("city", address.get("town", address.get("village", address.get("suburb", address.get("locality", name or "Current Location")))))
                
                osm_country = address.get("country", "")
                osm_state = address.get("state", "")
                osm_district = address.get("state_district", address.get("county", ""))
                
                if osm_country: country = osm_country
                if osm_state: state = osm_state
                if osm_district: district = osm_district
                
                # Filter out overly specific districts that are just local administrations
                if district and ("mandal" in district.lower() or district == name):
                    district = ""
                    
                # Sometimes the name comes back as the mandal itself if the zoom is off
                if name and "mandal" in name.lower():
                    name = name.lower().replace("mandal", "").strip().title()
                    
            else:
                if not name or name == city:
                    r2 = requests.get(f"http://api.openweathermap.org/geo/1.0/reverse?lat={lat}&lon={lon}&limit=1&appid={OWM_API_KEY}", timeout=5)
                    d2 = r2.json()
                    if d2 and len(d2) > 0:
                        name = d2[0].get("name", name or "Current Location")
                        if not country: country = d2[0].get("country", "")
                        if not state: state = d2[0].get("state", "")
        except:
            if not name: name = "Current Location"
    else:
        return None

    aqi_resp      = get_aqi_data(lat, lon)
    weather_resp  = get_weather_data(lat, lon)
    forecast_resp = get_forecast_data(lat, lon)

    if not aqi_resp or "list" not in aqi_resp:
        return None

    aqi_index  = aqi_resp["list"][0]["main"]["aqi"] # type: ignore
    components = aqi_resp["list"][0]["components"] # type: ignore
    
    pm2_5 = round(components.get("pm2_5", 0), 2)
    pm10  = round(components.get("pm10", 0), 2)
    
    real_aqi = calculate_epa_aqi(pm2_5, pm10)
    cat = get_aqi_category_info(real_aqi)

    weather = {}
    if weather_resp and "main" in weather_resp:
        weather = {
            "temp":        round(weather_resp["main"]["temp"], 1),
            "feels_like":  round(weather_resp["main"].get("feels_like", weather_resp["main"]["temp"]), 1),
            "humidity":    weather_resp["main"]["humidity"],
            "pressure":    weather_resp["main"].get("pressure", 0),
            "wind_speed":  round(float((weather_resp.get("wind", {}).get("speed") or 0) * 3.6), 1), # type: ignore
            "visibility":  round(float((weather_resp.get("visibility") or 0) / 1000), 1), # type: ignore
            "description": weather_resp["weather"][0]["description"].capitalize(),
            "icon":        weather_resp["weather"][0]["icon"],
        }

    forecast = []
    if forecast_resp and "list" in forecast_resp:
        for item in forecast_resp["list"][:24]:
            comp = item["components"]
            f_pm2_5 = round(comp.get("pm2_5", 0), 2)
            f_pm10 = round(comp.get("pm10", 0), 2)
            f_aqi = calculate_epa_aqi(f_pm2_5, f_pm10)
            
            forecast.append({
                "dt":    item["dt"],
                "aqi":   f_aqi,
                "pm2_5": f_pm2_5,
                "pm10":  f_pm10,
                "no2":   round(comp.get("no2", 0), 2),
                "o3":    round(comp.get("o3", 0), 2),
                "so2":   round(comp.get("so2", 0), 2),
                "co":    round(comp.get("co", 0), 2),
            })

    return {
        "city":    name,
        "country": country,
        "state":   state,
        "district": district,
        "lat":     lat,
        "lon":     lon,
        "aqi":             real_aqi,
        "aqi_100":         real_aqi,
        "aqi_label":       cat["label"],
        "aqi_color":       cat["color"],
        "aqi_emoji":       cat["emoji"],
        "aqi_description": cat["description"],
        "precautions":     "Wear a mask outdoors. Use an air purifier indoors. Avoid heavy outdoor exercise." if real_aqi >= 101 else ("No special precautions needed. Enjoy the fresh air!" if real_aqi <= 50 else "Unusually sensitive people should consider reducing prolonged outdoor exertion."),
        "pm2_5": pm2_5,
        "pm10":  pm10,
        "no2":   round(components.get("no2", 0), 2),
        "o3":    round(components.get("o3", 0), 2),
        "co":    round(components.get("co", 0), 2),
        "so2":   round(components.get("so2", 0), 2),
        "nh3":   round(components.get("nh3", 0), 2),
        "weather":  weather,
        "forecast": forecast,
        "timestamp": datetime.utcnow().isoformat()
    }

# -----------------------------
# Save to MongoDB
# -----------------------------
def save_to_mongo(data, user_id=None):
    """Upsert city record and increment search_count."""
    if searches_col is None:
        return
    try:
        query = {"city": data["city"]}
        if user_id:
            query["user_id"] = user_id
        else:
            query["user_id"] = None
            
        searches_col.update_one(
            query,
            {
                "$set": {
                    "user_id":       user_id,
                    "lat":           data.get("lat"),
                    "lon":           data.get("lon"),
                    "country":       data["country"],
                    "state":         data.get("state", ""),
                    "district":      data.get("district", ""),
                    "aqi":           data["aqi"],
                    "aqi_100":       data["aqi_100"],
                    "aqi_label":     data["aqi_label"],
                    "aqi_color":     data["aqi_color"],
                    "aqi_emoji":     data["aqi_emoji"],
                    "pm2_5":         data["pm2_5"],
                    "pm10":          data["pm10"],
                    "no2":           data["no2"],
                    "o3":            data["o3"],
                    "co":            data["co"],
                    "so2":           data["so2"],
                    "nh3":           data["nh3"],
                    "weather":       data["weather"],
                    "timestamp":     data["timestamp"],
                    "precautions":   data.get("precautions", "")
                },
                "$inc": {"search_count": 1}   # increment counter each search
            },
            upsert=True
        )
        print(f"✅ Saved '{data['city']}' to MongoDB")
    except Exception as e:
        print(f"❌ MongoDB save error: {e}")

# -----------------------------
# Routes
# -----------------------------
@app.route("/")
def home():
    return render_template("home.html")

@app.route("/search", methods=["GET", "POST"])
def search():
    if request.method == "POST":
        city = request.form.get("city", "").strip()
        if city:
            # Check for limit before redirecting
            if 'user_id' not in session and session.get('search_count', 0) >= 1:
                return redirect(url_for('login', error="You have reached the limit of 1 free search. Please login to continue."))
            return redirect(url_for("dashboard", city=city))
    return render_template("search.html")

@app.route("/dashboard")
def dashboard():
    city = request.args.get("city", "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    if not city and not (lat and lon):
        return redirect(url_for("search"))

    data = build_city_data(city=city, lat=lat, lon=lon)
    if not data:
        return render_template("search.html", error="Could not fetch data for this location. Please check your spelling or permissions.")

    # Check search limits for unauthenticated users
    if 'user_id' not in session:
        # If they haven't seen this specific city before in this session, possibly count it.
        # But for simplicity, if they load the dashboard with a valid city, check quota.
        # We will increment the search count only if it's a new search for the session or just broadly on dashboard load if they didn't hit refresh.
        # To avoid refreshing increasing count, track last city searched.
        if session.get('last_searched_city') != data['city']:
            if session['search_count'] >= 1:
                return redirect(url_for('login', error="You have reached the limit of 1 free search. Please login to continue."))
            session['search_count'] += 1
            session['last_searched_city'] = data['city']

    # Save to MongoDB every time dashboard is viewed
    save_to_mongo(data, session.get('user_id'))

    # Set cookie so nav bar keeps the city across pages
    resp = make_response(render_template("dashboard.html", data=data))
    if data["city"]:
        resp.set_cookie("last_city", data["city"], max_age=3600)
    if data.get("lat") and data.get("lon"):
        resp.set_cookie("last_lat", str(data["lat"]), max_age=3600)
        resp.set_cookie("last_lon", str(data["lon"]), max_age=3600)
    return resp

@app.route("/charts")
def charts():
    city = request.args.get("city", "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    
    # Fallback to cookie if city/coords not in URL
    if not city and not (lat and lon):
        city = request.cookies.get("last_city", "")
        lat = request.cookies.get("last_lat")
        lon = request.cookies.get("last_lon")
        
    if not city and not (lat and lon):
        return redirect(url_for("search"))

    data = build_city_data(city=city, lat=lat, lon=lon)
    if not data:
        return redirect(url_for("search"))

    if 'user_id' not in session and session.get('search_count', 0) >= 1:
        # Allow viewing if it's the exact same city they already searched
        if session.get('last_searched_city') != data['city']:
            return redirect(url_for('login', error="You have reached the limit of 1 free search. Please login to continue."))

    resp = make_response(render_template("charts.html", data=data))
    if data["city"]:
        resp.set_cookie("last_city", data["city"], max_age=3600)
    if data.get("lat") and data.get("lon"):
        resp.set_cookie("last_lat", str(data["lat"]), max_age=3600)
        resp.set_cookie("last_lon", str(data["lon"]), max_age=3600)
    return resp

@app.route("/map")
def map_view():
    city = request.args.get("city", "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    
    # Fallback to cookie if city/coords not in URL
    if not city and not (lat and lon):
        city = request.cookies.get("last_city", "")
        lat = request.cookies.get("last_lat")
        lon = request.cookies.get("last_lon")
        
    if not city and not (lat and lon):
        return redirect(url_for("search"))

    data = build_city_data(city=city, lat=lat, lon=lon)
    if not data:
        return redirect(url_for("search"))

    if 'user_id' not in session and session.get('search_count', 0) >= 1:
        # Allow viewing if it's the exact same city they already searched
        if session.get('last_searched_city') != data['city']:
            return redirect(url_for('login', error="You have reached the limit of 1 free search. Please login to continue."))

    resp = make_response(render_template("map.html", data=data))
    if data["city"]:
        resp.set_cookie("last_city", data["city"], max_age=3600)
    if data.get("lat") and data.get("lon"):
        resp.set_cookie("last_lat", str(data["lat"]), max_age=3600)
        resp.set_cookie("last_lon", str(data["lon"]), max_age=3600)
    return resp

@app.route("/history")
def history():
    if 'user_id' not in session:
        return render_template("history.html", records=[], error="Please <a href='/login'>login</a> to view your search history.")
    if searches_col is None:
        return render_template("history.html", records=[], error="MongoDB not connected.")
    
    user_id = session.get('user_id')
    records = list(
        searches_col.find({"user_id": user_id}, {"_id": 0})
        .sort("timestamp", -1)
        .limit(20)
    )
    return render_template("history.html", records=records)

@app.route("/history/delete/<city>", methods=["POST"])
def delete_history(city):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if searches_col is not None:
        user_id = session.get('user_id')
        searches_col.delete_one({"city": city, "user_id": user_id})
    return redirect(url_for('history'))

@app.route("/geosearch")
def geosearch():
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    if lat and lon:
        resp = make_response(redirect(url_for("dashboard", lat=lat, lon=lon)))
        resp.set_cookie("last_city", "", expires=0)
        resp.set_cookie("last_lat", str(lat), max_age=3600)
        resp.set_cookie("last_lon", str(lon), max_age=3600)
        return resp
    return redirect(url_for("search"))

@app.route("/health")
def health():
    return render_template("health.html")

@app.route("/api/city-data")
def api_city_data():
    city = request.args.get("city", "").strip()
    if not city:
        return jsonify({"error": "city parameter required"}), 400
    data = build_city_data(city)
    if not data:
        return jsonify({"error": "City not found"}), 404
    return jsonify(data)

# -----------------------------
# Authentication Routes
# -----------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        
        if not email or not password:
            return render_template("register.html", error="Email and password are required.")
            
        if users_col is None:
            return render_template("register.html", error="Database connection error. Try again later.")

        existing_user = users_col.find_one({"email": email})
        if existing_user:
            return render_template("register.html", error="Email already exists. Please login.")

        hashed_password = generate_password_hash(password)
        users_col.insert_one({"email": email, "password": hashed_password})
        
        return redirect(url_for("login", success="Account created successfully. Please login."))
        
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    error = request.args.get("error")
    success = request.args.get("success")
    
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        
        if not email or not password:
            return render_template("login.html", error="Email and password are required.")
            
        if users_col is None:
            return render_template("login.html", error="Database connection error. Try again later.")

        user = users_col.find_one({"email": email})
        
        if user and check_password_hash(user["password"], password):
            session['user_id'] = str(user["_id"])
            session['email'] = user["email"]
            # After logging in, let them access previously searched items or new ones.
            return redirect(url_for("home"))
        else:
            return render_template("login.html", error="Invalid email or password.")

    return render_template("login.html", error=error, success=success)

@app.route("/logout")
def logout():
    session.pop('user_id', None)
    session.pop('email', None)
    session.pop('search_count', None) # reset count on logout so if they are guest again
    return redirect(url_for("home"))

@app.route("/forgot_password", methods=["GET", "POST"])
def forgot_password():
    success = None
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email:
            error = "Please enter your email."
        elif users_col is None:
            error = "Database connection error."
        else:
            user = users_col.find_one({"email": email})
            if user:
                # Generate a 6-digit OTP
                otp = str(random.randint(100000, 999999))
                expiry = datetime.utcnow() + timedelta(minutes=15)
                
                # Save OTP to db
                users_col.update_one({"email": email}, {"$set": {"reset_otp": otp, "reset_otp_expiry": expiry}})
                
                # Send email
                smtp_server = "smtp.gmail.com"
                smtp_port = 587
                
                smtp_username = "abhinaynamilakonda@gmail.com"
                smtp_password = "iqoy loyj nuwy biss"
                
                try:
                    msg = MIMEText(f"Hello,\n\nYour OTP Code is: {otp}\n\nThis code will expire in 15 minutes.\n\nIf you did not request a password reset, please ignore this email.")
                    msg['Subject'] = 'AirPulse - Your OTP Code'
                    msg['From'] = f"AirPulse <{smtp_username}>"
                    msg['To'] = email

                    with smtplib.SMTP(smtp_server, smtp_port) as server:
                        server.starttls()
                        server.login(smtp_username, smtp_password)
                        server.send_message(msg)
                    
                    print(f"✅ OTP email sent to {email}")
                except Exception as e:
                    print(f"❌ Failed to send email: {e}")
                
                # Redirect to reset password if user is valid
                return redirect(url_for('reset_password', email=email))
            else:
                error = "Email not found. <br> <a href='/register'>Click here to register</a>."
            
    return render_template("forgot_password.html", error=error, success=success)

@app.route("/reset_password/<email>", methods=["GET", "POST"])
def reset_password(email):
    if users_col is None:
        return render_template("reset_password.html", email=email, error="Database connection error.")
        
    if request.method == "POST":
        # The user has to provide the 6 digit OTP and the new password
        user_otp = request.form.get("otp", "").strip()
        password = request.form.get("password")
        
        if not user_otp or not password:
            return render_template("reset_password.html", email=email, error="Both OTP and Password are required.")
            
        # Verify OTP
        user = users_col.find_one({
            "email": email,
            "reset_otp": user_otp,
            "reset_otp_expiry": {"$gt": datetime.utcnow()}
        })
        
        if not user:
            return render_template("reset_password.html", email=email, error="Invalid or expired OTP. Please try again.")
            
        # If valid, hash new password and clear the OTP
        hashed_password = generate_password_hash(password)
        
        users_col.update_one(
            {"_id": user["_id"]}, 
            {
                "$set": {"password": hashed_password},
                "$unset": {"reset_otp": "", "reset_otp_expiry": ""}
            }
        )
        
        return redirect(url_for("login", success="OTP Verified ✅. Password successfully reset. You can now login."))
        
    return render_template("reset_password.html", email=email)

# -----------------------------
# Run Server
# -----------------------------
if __name__ == "__main__":
    app.run(debug=True)