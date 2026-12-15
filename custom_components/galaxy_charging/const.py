"""Constants for the Geely Galaxy home charging pile integration."""

from __future__ import annotations

DOMAIN = "galaxy_charging"
MANUFACTURER = "Geely Galaxy"

# Cloud endpoints.  The home charging pile lives on the recharge gateway, which
# is a different cloud than the vehicle API.
USER_API_BASE = "https://galaxy-user-api.geely.com"
RECHARGE_API_BASE = "https://api-recharge.geely.com"

# Aliyun API gateway application keys used by the official Android app.
USER_API_APP_KEY = 204179735
USER_API_APP_SECRET = "UhmsX3xStU4vrGHGYtqEXahtkYuQncMf"
USER_API_APP_CODE = "galaxy-app-user"

RECHARGE_APP_KEY = 204195485
RECHARGE_APP_SECRET = "CqPwP83wzdjesmLeDuzK6SljsYN5PvRM"

# Login / captcha gateway application used by the 2.0.0 client.
LOGIN_AUTH_APP_KEY = 204925390
LOGIN_AUTH_APP_SECRET = "bVy52qsT6U5ElPOZN4vTkhnMdzedMjx6"
LOGIN_AUTH_APP_CODE = "galaxy-app-user"

# Client-side password transform used by `pwdLogin`: AES-128-CBC with PKCS7
# padding, where this ASCII string is both the key and the IV.  The key is a
# client constant and is never sent to the server.
LOGIN_PASSWORD_KEY = b"db2139561c9fe068"

# Tenant / channel identifiers sent by the Android client.
TENANT_ID = "569001701001"
RECHARGE_CHANNEL_ID = "01701001"
OAUTH_CLIENT_ID = "30000023"

# OAuth exchange used to obtain a recharge module token.
OAUTH_CODE_PATH = "/api/v1/oauth2/code"
OAUTH_CODE_QUERY = (
    "scope=snsapiUserinfo&response_type=code&isDestruction=false"
    f"&state=1&client_id={OAUTH_CLIENT_ID}"
)

USER_REFRESH_PATH = "/api/v1/login/refresh"

# Home-pile v2 API (GeeTest login + OAuth code -> haohan JWT).
HAOHAN_API_BASE = "https://sea-home-prod.haohanpower.tech"
HAOHAN_SOURCE_TYPE_KEY = "0010000"
HAOHAN_APP_ID = "21001"
HAOHAN_CHANNEL_ID = "100000010"
HAOHAN_SYSTEM = "15"
HAOHAN_SDK_VERSION = "1.2.2.2"
HAOHAN_TOKEN_PATH = "/app/login/v1/getTokenByCode"
HAOHAN_JWT_PATH = "/app/login/v1/getJwtAuthorizationByToken"
HAOHAN_EQUIPMENTS_PATH = "/app/equipment/v2/manage/getMyEquipments"
HAOHAN_EQUIPMENT_CONFIG_PATH = "/app/equipment/v2/manage/getEquipmentConfigCenter"
HAOHAN_EQUIPMENT_INFO_PATH = "/app/equipment/v2/manage/getEquipmentUserSimpleInfo"
HAOHAN_VINS_PATH = "/app/equipment/v2/manage/getEquipmentVins"
HAOHAN_PNC_OPEN_PATH = "/app/equipment/v2/manage/openEquipmentPnc"
HAOHAN_PNC_CLOSE_PATH = "/app/equipment/v2/manage/closeEquipmentPnc"
HAOHAN_VIN_BIND_PATH = "/app/equipment/v2/manage/bindEquipmentVin"
HAOHAN_VIN_ACTIVE_PATH = "/app/equipment/v2/manage/activeEquipmentVin"
HAOHAN_VIN_UNBIND_PATH = "/app/equipment/v2/manage/unBindEquipmentVin"
HAOHAN_BOOK_GET_PATH = "/app/equipment/v2/charge/getBookCharge"
HAOHAN_BOOK_SET_PATH = "/app/equipment/v2/charge/setBookCharge"
HAOHAN_CHARGE_STATUS_PATH = "/app/equipment/v2/charge/getChargeStatus"
HAOHAN_DISCHARGE_START_PATH = "/app/equipment/v2/charge/startDischarge"
HAOHAN_DISCHARGE_STOP_PATH = "/app/equipment/v2/charge/stopDischarge"
HAOHAN_DISCHARGE_ORDERS_PATH = "/app/equipment/v2/charge/getDischargeOrders"

SECURITY_CONFIG_PATH = "/api/v1/security/config"
GEE_TEST_VALIDATE_PATH = "/api/v1/security/geeTestV4/validate"
LOGIN_PASSWORD_PATH = "/api/v1/login/pwdLogin"
LOGIN_SMS_SEND_PATH = "/api/v1/login/sendSms"
LOGIN_SMS_PATH = "/api/v1/login/mobileCodeLogin"
RECHARGE_AUTH_TOKEN_PATH = "/login/auth-token"
RECHARGE_USERINFO_PATH = "/login/userinfo"

PILE_LIST_PATH = "/app/hcharger/getMyPilingsNew"
PILE_DETAIL_PATH = "/app/hcharger/getPlingsDetailNew"
CHARGE_PRECHECK_PATH = "/app/hcharger/chargePreCheck"
CHARGE_START_PATH = "/app/hcharger/startCharge"
CHARGING_DATA_PATH = "/app/hcharger/getChargingData"

# Header values sent by the official client.  The app version is informational
# only: none of these headers are signed.
USER_AGENT = "ALIYUN-ANDROID-UA"
APP_ID = "galaxy-app"
APP_VERSION = "1.39.0"
LOGIN_APP_VERSION = "2.0.0"
# Device model reported during login.  The official app sends the phone model;
# report a common Android model rather than the user's actual device.
LOGIN_DEVICE_MODEL = "Pixel 7"

# Charging pile status codes observed in the Android client.
STATUS_IDLE = 0
STATUS_CONNECTED = 1
STATUS_CHARGING = 2
STATUS_FAULT = 3
STATUS_WAITING = 4

STATUS_LABELS: dict[int, str] = {
    STATUS_IDLE: "idle",
    STATUS_CONNECTED: "connected",
    STATUS_CHARGING: "charging",
    STATUS_FAULT: "fault",
    STATUS_WAITING: "waiting",
}
STATUS_OPTIONS = list(STATUS_LABELS.values())

# Charge action values for `chargePreCheck` / `startCharge`.
CHARGE_ACTION_START = "0"
CHARGE_ACTION_STOP = "1"

DEFAULT_BOOKING_START = "22:00"
DEFAULT_BOOKING_END = "06:00"

DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 20
MAX_SCAN_INTERVAL = 1800

USER_TOKEN_REFRESH_SECONDS = 20 * 60
RECHARGE_TOKEN_REFRESH_MARGIN = 120

REQUEST_TIMEOUT = 25
