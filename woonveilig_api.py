"""
WoonVeilig (Egardia) API Client

Reverse-engineered from the WoonVeilig Android app v2.22.6.
Provides OAuth2 authentication and access to the Egardia cloud API.
"""

import json
import os
import time
from pathlib import Path
from typing import List, Optional, Tuple

import requests


class WoonVeiligError(Exception):
    """Base exception for WoonVeilig API errors."""
    pass


class AuthenticationError(WoonVeiligError):
    """Authentication failed."""
    pass


class WoonVeiligClient:
    """Client for the WoonVeilig/Egardia cloud API."""

    BASE_URL = "https://my.egardia.com"
    TOKEN_ENDPOINT = "/egardiaOauth/oauth/token"
    
    # OAuth2 client credentials extracted from app reverse engineering.
    # The app uses HTTP Basic Auth with client_id and empty secret.
    CLIENT_ID = "androidClient"
    CLIENT_SECRET = ""  # Empty secret - public mobile client
    
    # API endpoints (from app reverse engineering)
    ENDPOINTS = {
        "alarm_status": "/egardiaOauth/secure/v1/alarmsystem/account",
        "alarm_log_total": "/egardiaOauth/secure/v1/alarmlog/log/total/",
        "alarm_log": "/egardiaOauth/secure/v1/alarmlog/log/start/{start}/amount/{amount}",
        "alarm_log_detail": "/egardiaOauth/secure/v1/alarmlog/log/{notification_id}",
        "alarm_system": "/egardiaOauth/secure/v1/alarmsystem/",
        "alarm_accessories": "/egardiaOauth/secure/v1/alarmsystem/accessories/",
        "alarm_account_type": "/egardiaOauth/secure/v1/alarmsystem/account-type",
        "home_details": "/egardiaOauth/secure/v1/alarmsystem/home-details/",
        "gateway_status": "/egardiaOauth/secure/v1/gateway/siren",
        "gateway_schedule": "/egardiaOauth/secure/v1/gateway/schedule",
        "devices": "/egardiaOauth/secure/v1/device/sensor",
        "device_detail": "/egardiaOauth/secure/v1/device/sensor/{device_id}",
        "residents": "/egardiaOauth/secure/v1/resident/basic",
        "resident_auth": "/egardiaOauth/secure/v1/resident/auth",
        "contacts": "/egardiaOauth/secure/v1/addressbook/contact",
        "contact_detail": "/egardiaOauth/secure/v1/addressbook/contact/{person_id}",
    }

    # App version for the X-Mobile-Application-Context header
    APP_VERSION = "2.22.6"

    def __init__(self, token_file: Optional[str] = None, debug: bool = False):
        self.debug = debug
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "okhttp/4.12.0",
            "Accept": "application/json",
            "X-Mobile-Application-Context": f"platform=android/version={self.APP_VERSION}/app_type=alarmsystem",
        })
        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.token_expiry: float = 0
        self.token_file = token_file or str(
            Path.home() / ".woonveilig" / "token.json"
        )
        self._load_token()

    def _load_token(self):
        """Load saved token from disk."""
        try:
            if os.path.exists(self.token_file):
                with open(self.token_file, "r") as f:
                    data = json.load(f)
                self.access_token = data.get("access_token")
                self.refresh_token = data.get("refresh_token")
                self.token_expiry = data.get("expiry", 0)
        except (json.JSONDecodeError, IOError):
            pass

    def _save_token(self):
        """Save token to disk."""
        os.makedirs(os.path.dirname(self.token_file), exist_ok=True)
        with open(self.token_file, "w") as f:
            json.dump({
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "expiry": self.token_expiry,
            }, f, indent=2)

    def login(self, username: str, password: str) -> dict:
        """
        Authenticate using OAuth2 password grant.
        The Android app sends client_id as a form field parameter
        (Retrofit @Field annotation), not via HTTP Basic Auth.
        """
        try:
            url = f"{self.BASE_URL}{self.TOKEN_ENDPOINT}"
            data = {
                "grant_type": "password",
                "client_id": self.CLIENT_ID,
                "username": username,
                "password": password,
            }
            
            if self.debug:
                print(f"[DEBUG] POST {url}")
                print(f"[DEBUG] Form data: grant_type=password, client_id={self.CLIENT_ID}, username={username}, password=***")
            
            response = self.session.post(
                url, data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=30,
            )
            
            if self.debug:
                print(f"[DEBUG] Response: {response.status_code} {response.text[:300]}")
            
            if response.status_code == 200:
                token_data = response.json()
                self.access_token = token_data.get("access_token")
                self.refresh_token = token_data.get("refresh_token")
                expires_in = token_data.get("expires_in", 3600)
                self.token_expiry = time.time() + expires_in - 60
                self._save_token()
                return token_data
            elif response.status_code == 400:
                error_data = response.json()
                error_desc = error_data.get("error_description", "Unknown error")
                raise AuthenticationError(f"Login failed: {error_desc}")
            elif response.status_code == 401:
                error_data = response.json()
                error_desc = error_data.get("error_description", "Unknown error")
                raise AuthenticationError(f"Client authentication failed: {error_desc}")
            else:
                raise AuthenticationError(
                    f"HTTP {response.status_code}: {response.text}"
                )
                
        except requests.RequestException as e:
            raise AuthenticationError(f"Connection error: {e}")

    def refresh(self) -> dict:
        """Refresh the access token using the refresh token."""
        if not self.refresh_token:
            raise AuthenticationError("No refresh token available. Please login again.")

        try:
            response = self.session.post(
                f"{self.BASE_URL}{self.TOKEN_ENDPOINT}",
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.CLIENT_ID,
                    "refresh_token": self.refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=30,
            )
            
            if response.status_code == 200:
                token_data = response.json()
                self.access_token = token_data.get("access_token")
                if token_data.get("refresh_token"):
                    self.refresh_token = token_data["refresh_token"]
                expires_in = token_data.get("expires_in", 3600)
                self.token_expiry = time.time() + expires_in - 60
                self._save_token()
                return token_data
            else:
                raise AuthenticationError("Token refresh failed. Please login again.")
                
        except requests.RequestException as e:
            raise AuthenticationError(f"Token refresh failed: {e}")

    def _ensure_auth(self):
        """Ensure we have a valid access token."""
        if not self.access_token:
            raise AuthenticationError("Not authenticated. Please login first.")
        
        if time.time() >= self.token_expiry and self.refresh_token:
            self.refresh()

    def _request(self, method: str, endpoint: str, **kwargs) -> requests.Response:
        """Make an authenticated API request."""
        self._ensure_auth()
        
        url = f"{self.BASE_URL}/{endpoint.lstrip('/')}"
        headers = kwargs.pop("headers", {})
        headers["x-access-token"] = self.access_token
        headers["Authorization"] = f"Bearer {self.access_token}"
        
        response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
        
        if response.status_code == 401:
            # Token expired, try refresh
            try:
                self.refresh()
                headers["x-access-token"] = self.access_token
                headers["Authorization"] = f"Bearer {self.access_token}"
                response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
            except AuthenticationError:
                raise AuthenticationError("Session expired. Please login again.")
        
        return response

    def _try_control_requests(self, candidates: List[Tuple[str, str, Optional[dict]]]) -> dict:
        """Try multiple control endpoint variants and return first successful response."""
        attempts = []
        for method, endpoint, payload in candidates:
            kwargs = {}
            if payload is not None:
                kwargs["json"] = payload
            response = self._request(method, endpoint, **kwargs)
            if 200 <= response.status_code < 300:
                try:
                    return response.json()
                except ValueError:
                    return {"status_code": response.status_code, "text": response.text}
            attempts.append(f"{method} {endpoint} -> {response.status_code}")

        raise WoonVeiligError(
            "Failed to change alarm state. Tried: " + ", ".join(attempts)
        )

    def get_alarm_log_total(self) -> int:
        """Get total number of alarm log entries."""
        response = self._request("GET", self.ENDPOINTS["alarm_log_total"])
        response.raise_for_status()
        data = response.json()
        # Response format: {"totalLogAmount": N}
        if isinstance(data, dict):
            return data.get("totalLogAmount", 0)
        return 0

    def get_alarm_logs(self, start: int = 0, amount: int = 50) -> list:
        """Get alarm log entries."""
        endpoint = self.ENDPOINTS["alarm_log"].format(start=start, amount=amount)
        response = self._request("GET", endpoint)
        response.raise_for_status()
        data = response.json()
        # Response can be a list or wrapped in an object
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("alarmLogInformations", data.get("items", [data]))
        return []

    def get_alarm_log_detail(self, notification_id: str) -> dict:
        """Get details for a specific alarm log entry."""
        endpoint = self.ENDPOINTS["alarm_log_detail"].format(
            notification_id=notification_id
        )
        response = self._request("GET", endpoint)
        response.raise_for_status()
        return response.json()

    def get_alarm_status(self) -> dict:
        """Get current alarm system status."""
        response = self._request("GET", self.ENDPOINTS["alarm_status"])
        response.raise_for_status()
        return response.json()

    def get_alarm_system(self) -> dict:
        """Get alarm system details."""
        response = self._request("GET", self.ENDPOINTS["alarm_system"])
        response.raise_for_status()
        return response.json()

    def get_devices(self) -> list:
        """Get list of devices/sensors."""
        response = self._request("GET", self.ENDPOINTS["devices"])
        response.raise_for_status()
        return response.json()

    def get_residents(self) -> list:
        """Get list of residents."""
        response = self._request("GET", self.ENDPOINTS["residents"])
        response.raise_for_status()
        return response.json()

    def get_home_details(self) -> dict:
        """Get home details."""
        response = self._request("GET", self.ENDPOINTS["home_details"])
        response.raise_for_status()
        return response.json()

    def get_contacts(self) -> list:
        """Get contact list from address book."""
        response = self._request("GET", self.ENDPOINTS["contacts"])
        response.raise_for_status()
        return response.json()

    def get_contact_detail(self, person_id: str) -> dict:
        """Get details for a single contact."""
        endpoint = self.ENDPOINTS["contact_detail"].format(person_id=person_id)
        response = self._request("GET", endpoint)
        response.raise_for_status()
        return response.json()

    def set_alarm_mode(self, mode: str) -> dict:
        """Set alarm mode to one of: home, away, disarm.

        The mobile API has had small endpoint variations over time, so we try
        several known patterns to maximize compatibility.
        """
        normalized_mode = mode.lower().strip()
        if normalized_mode not in {"home", "away", "disarm"}:
            raise ValueError("mode must be one of: home, away, disarm")

        candidate_endpoints = [
            ("POST", f"/egardiaOauth/secure/v1/alarmsystem/arm/{normalized_mode}", None),
            ("POST", f"/egardiaOauth/secure/v1/alarmsystem/{normalized_mode}", None),
            ("POST", f"/egardiaOauth/secure/v1/gateway/{normalized_mode}", None),
            ("PUT", "/egardiaOauth/secure/v1/alarmsystem/account", {"state": normalized_mode}),
            ("PUT", "/egardiaOauth/secure/v1/alarmsystem/account", {"alarmState": normalized_mode}),
            ("POST", "/egardiaOauth/secure/v1/gateway/siren", {"state": normalized_mode}),
        ]

        return self._try_control_requests(candidate_endpoints)

    @property
    def is_authenticated(self) -> bool:
        """Check if client has a valid (or potentially refreshable) token."""
        return self.access_token is not None
