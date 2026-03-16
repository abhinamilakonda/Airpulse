# AirPulse — Air Quality Monitoring Dashboard

A beautiful, full-stack Python/Flask web application for real-time air quality monitoring worldwide.

## Features

- 🌍 **Real-time AQI data** via OpenWeatherMap API
- 📊 **10+ interactive charts** (line, bar, radar, doughnut, polar, heatmap, stacked area, gauge)
- 🗄️ **MongoDB Atlas** for persistent search history
- 🏥 **Health advice** based on AQI levels
- 📱 **Responsive** — works on mobile & desktop

## Setup

### 1. Clone and install dependencies

```bash
cd airquality
pip install -r requirements.txt
```

### 2. Get API Keys

**OpenWeatherMap (Free):**
1. Sign up at https://openweathermap.org/api
2. Subscribe to "Air Pollution API" (free tier)
3. Copy your API key

**MongoDB Atlas (Free):**
1. Sign up at https://cloud.mongodb.com
2. Create a free M0 cluster
3. Create a database user
4. Whitelist your IP (or use 0.0.0.0/0 for all)
5. Get your connection string from "Connect > Drivers"

### 3. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:
```
OWM_API_KEY=your_actual_openweathermap_api_key
MONGO_URI=mongodb+srv://username:password@cluster0.xxxxx.mongodb.net/airquality?retryWrites=true&w=majority
```

### 4. Run the application

```bash
python app.py
```

Visit: http://localhost:5000

## Pages

| Route | Description |
|-------|-------------|
| `/` | Home — landing page |
| `/search` | Search a city |
| `/dashboard?city=Delhi` | AQI dashboard |
| `/charts?city=Delhi` | Visualization charts |
| `/history` | Searched cities (MongoDB) |
| `/health` | Health advice guide |

## Tech Stack

- **Backend:** Python, Flask
- **Database:** MongoDB Atlas (pymongo)
- **APIs:** OpenWeatherMap (Air Pollution + Weather + Geocoding)
- **Charts:** Chart.js 4.4
- **Fonts:** Syne, DM Sans, JetBrains Mono
- **Icons:** Font Awesome 6

## Chart Types (Charts Page)

1. 24h AQI Forecast Line (gradient fill)
2. Multi-pollutant Lines (PM2.5, PM10, NO₂, O₃)
3. Pollution Radar vs safe limits
4. Pollutant Doughnut Distribution
5. Polar Area Magnitude
6. AQI Gauge
7. Hourly PM2.5 & PM10 Bar
8. Hourly NO₂ & O₃ Bar
9. Heatmap Grid (color-coded AQI)
10. Stacked Area Chart
