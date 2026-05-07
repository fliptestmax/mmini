import os
import requests
import searoute as sr
from groq import Groq
from thefuzz import process
from prettytable import PrettyTable
from geopy.geocoders import Nominatim
from dotenv import load_dotenv

# --- 1. CONFIGURATION & KEYS ---
load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
AIS_KEY = os.getenv("AISSTREAM_API_KEY")

# Ships you track often (helps the code fix typos automatically)
COMMON_SHIPS = [
    "EMMA MAERSK", "INS VIKRANT", "EVER GIVEN", "TI EUROPE",
    "MSC OSCAR", "CSCL GLOBE", "HMM ALGECIRAS", "MOL TRIUMPH"
]

# Initialize external services
client = Groq(api_key=GROQ_API_KEY)
# Give the geolocator a unique name to avoid being blocked
geolocator = Nominatim(user_agent="aegis_intel_v2_2026")


# --- 2. VALIDATION TOOLS ---

def is_valid_imo(imo):
    """Checks the 7-digit IMO checksum mathematically."""
    imo = str(imo).strip().upper().replace("IMO", "")
    if not imo.isdigit() or len(imo) != 7:
        return False

    digits = [int(d) for d in imo]
    # Checksum Rule: (D1*7)+(D2*6)+(D3*5)+(D4*4)+(D5*3)+(D6*2)
    # Last digit of sum must match D7.
    check_sum = sum(digits[i] * (7 - i) for i in range(6))
    return check_sum % 10 == digits[6]


def normalize_input(user_input):
    """Corrects typos (emma mers -> EMMA MAERSK) and handles casing."""
    clean = user_input.strip().upper()

    # Check if user entered an IMO
    if clean.isdigit() and len(clean) == 7:
        if is_valid_imo(clean):
            return clean, "IMO"
        return None, "INVALID_IMO"

    # Fuzzy matching for names
    best_match, score = process.extractOne(clean, COMMON_SHIPS)
    if score > 75:  # High confidence typo fix
        if clean != best_match:
            print(f"💡 Typo/Casing auto-corrected: '{user_input}' -> '{best_match}'")
        return best_match, "NAME"

    # If no close match, try searching with original (might be a ship not in our list)
    return clean, "NAME"


# --- 3. DATA FETCHING & ENRICHMENT ---

def get_live_weather(lat, lon):
    """Fetches real-time wave height from Open-Meteo (Free)."""
    try:
        url = f"https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}&current=wave_height"
        res = requests.get(url, timeout=5).json()
        wave = res['current']['wave_height']
        status = "⚠️ ROUGH" if wave > 2.5 else "✅ CALM"
        return f"{wave}m {status}"
    except:
        return "N/A"


def get_port_and_geo(lat, lon):
    """Finds nearest port and human-readable address."""
    try:
        # 1. Address
        loc = geolocator.reverse(f"{lat}, {lon}", language='en', timeout=3)
        addr = loc.address if loc else "Open Sea"

        # 2. Nearest Port (searoute)
        # searoute uses [lon, lat]
        route = sr.searoute([lon, lat], [0, 0], units="naut", include_ports=True)
        port_info = route['properties'].get('port_origin', {})
        dist = round(route['properties'].get('length', 0), 1)

        p_name = f"{port_info.get('name', 'Unknown')} ({port_info.get('cty', '??')})"
        return addr, p_name, f"{dist} NM"
    except:
        return "Unknown Location", "Unknown Port", "N/A"


def fetch_ais_data(target):
    """Main API call to DataDocked."""
    url = "https://datadocked.com/api/vessels_operations/get-vessel-info"
    headers = {"x-api-key": AIS_KEY}
    try:
        res = requests.get(url, headers=headers, params={"imo_or_mmsi": target}, timeout=10)
        return res.json() if res.status_code == 200 else None
    except:
        return None


# --- 4. THE MAIN INTERFACE ---

def run_agent():
    print("\n🚢 " + "=" * 65 + " 🚢")
    print("      AGS MARITIME INTELLIGENCE | VALIDATED & ENRICHED")
    print("=" * 71)

    while True:
        user_input = input("\nEnter Ship Name or 7-digit IMO (or 'exit'): ").strip()
        if user_input.lower() in ['exit', 'quit']: break

        # STEP 1: PRE-API VALIDATION
        target, input_type = normalize_input(user_input)

        if input_type == "INVALID_IMO":
            print(f"❌ VALIDATION ERROR: '{user_input}' failed the mathematical IMO checksum.")
            continue

        print(f"📡 Analyzing... [Type: {input_type} | Target: {target}]")

        # STEP 2: FETCH DATA
        data = fetch_ais_data(target)
        if not data or "error" in data:
            print(f"⚠️ NOT FOUND: Vessel '{target}' not found in live database.")
            continue

        # STEP 3: ENRICH DATA
        lat, lon = data.get("latitude"), data.get("longitude")
        address, near_port, dist_to_land = get_port_and_geo(lat, lon)
        weather = get_live_weather(lat, lon)

        # STEP 4: DISPLAY TABLE
        table = PrettyTable(["Intelligence Field", "Live Status"])
        table.align = "l"
        table.max_width["Live Status"] = 60

        table.add_row(["NAME", data.get("name")])
        table.add_row(["IMO / MMSI", f"{data.get('imo')} / {data.get('mmsi')}"])
        table.add_row(["FLAG", data.get("country", "Unknown")])
        table.add_row(["---", "---"])
        table.add_row(["GEO-LOCATION", address])
        table.add_row(["SEA STATE", weather])
        table.add_row(["---", "---"])
        table.add_row(["REPORTED DEST", data.get("destination") or "Unknown"])
        table.add_row(["NEAREST PORT", near_port])
        table.add_row(["DISTANCE TO LAND", dist_to_land])
        table.add_row(["NAV STATUS", data.get("nav_status") or "Underway"])

        print(table)


if __name__ == "__main__":
    run_agent()