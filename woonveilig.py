#!/usr/bin/env python3
"""
WoonVeilig CLI - Command line interface for the WoonVeilig alarm system.

Usage:
    python woonveilig.py login
    python woonveilig.py logs
    python woonveilig.py status
"""

import json
import os
import sys

import click
from dotenv import load_dotenv

from woonveilig_api import WoonVeiligClient, AuthenticationError, WoonVeiligError

load_dotenv()


def get_client(debug: bool = False) -> WoonVeiligClient:
    """Create and return an API client."""
    return WoonVeiligClient(debug=debug)


def get_client_from_ctx(ctx) -> WoonVeiligClient:
    """Create a client using global CLI context."""
    return get_client(debug=ctx.obj.get("debug", False))


def emit_output(data):
    """Emit command output as plain JSON."""
    click.echo(json.dumps(data, indent=2, default=str))


def emit_error(message: str, exit_code: int = 1):
    """Emit machine-readable error output and exit."""
    emit_output({"ok": False, "error": message})
    sys.exit(exit_code)


@click.group()
@click.version_option(version="0.1.0", prog_name="woonveilig-cli")
@click.option("--debug", is_flag=True, help="Enable debug output")
@click.pass_context
def cli(ctx, debug):
    """WoonVeilig (Egardia) alarm system CLI.
    
    Access your alarm logs, status, and manage your system from the terminal.
    Reverse-engineered from the official WoonVeilig mobile app.
    """
    ctx.ensure_object(dict)
    ctx.obj["debug"] = debug


@cli.command()
@click.option("--username", "-u", envvar="WOONVEILIG_USERNAME", help="Your WoonVeilig username (screen name)")
@click.option("--password", "-p", envvar="WOONVEILIG_PASSWORD", help="Your WoonVeilig password")
@click.pass_context
def login(ctx, username: str, password: str):
    """Authenticate with WoonVeilig and store the session token."""
    if not username:
        username = click.prompt("Username (screen name)")
    if not password:
        password = click.prompt("Password", hide_input=True)

    client = get_client_from_ctx(ctx)
    
    try:
        token_data = client.login(username, password)
        emit_output({
            "ok": True,
            "message": "Successfully authenticated",
            "expires_in": token_data.get("expires_in", "unknown"),
            "token_file": client.token_file,
        })
    except AuthenticationError as e:
        error = {"ok": False, "error": f"Authentication failed: {e}"}
        if "Bad credentials" in str(e):
            error["hint"] = [
                "Use your screen name username (emails are not accepted)",
                "Password is the same as for the WoonVeilig mobile app",
                "This is your cloud account, not the local alarm panel code",
                "Try resetting your password at https://service.woonveilig.nl",
            ]
        emit_output(error)
        sys.exit(1)


@cli.command()
def logout():
    """Remove stored authentication token."""
    client = get_client()
    if os.path.exists(client.token_file):
        os.remove(client.token_file)
        emit_output({"ok": True, "message": "Token removed. Logged out."})
    else:
        emit_output({"ok": True, "message": "No stored token found."})


@cli.command("test-auth")
@click.option("--username", "-u", envvar="WOONVEILIG_USERNAME", help="Your WoonVeilig username (screen name)")
@click.option("--password", "-p", envvar="WOONVEILIG_PASSWORD", help="Your WoonVeilig password")
@click.pass_context
def test_auth(ctx, username: str, password: str):
    """Test authentication with verbose diagnostics."""
    import requests as req
    
    if not username:
        username = click.prompt("Username (screen name)")
    if not password:
        password = click.prompt("Password", hide_input=True)
    
    url = "https://my.egardia.com/egardiaOauth/oauth/token"
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "okhttp/4.12.0",
    }
    
    debug_enabled = ctx.obj.get("debug", False)
    
    # Method 1: Exact app behavior (client_id as form field)
    resp = req.post(url, data={
        "grant_type": "password",
        "client_id": "androidClient",
        "username": username,
        "password": password,
    }, headers=headers)
    if resp.status_code == 200:
        emit_output({"ok": True, "method": 1, "status_code": resp.status_code})
        return
    
    # Method 2: normalize if user accidentally provided an email
    if "@" in username:
        alt_username = username.split("@")[0]
        resp = req.post(url, data={
            "grant_type": "password",
            "client_id": "androidClient",
            "username": alt_username,
            "password": password,
        }, headers=headers)
        if resp.status_code == 200:
            emit_output({"ok": True, "method": 2, "status_code": resp.status_code, "normalized_username": alt_username})
            return
    
    # Method 3: HTTP Basic Auth for client
    resp = req.post(url, data={
        "grant_type": "password",
        "username": username,
        "password": password,
    }, auth=("androidClient", ""), headers=headers)
    if resp.status_code == 200:
        emit_output({"ok": True, "method": 3, "status_code": resp.status_code})
        return

    details = {
        "ok": False,
        "error": "All authentication methods failed",
        "troubleshooting": [
            "Reset your password at https://service.woonveilig.nl",
            "Log into the WoonVeilig mobile app with the new password",
            "Then try this CLI with your screen name username + new password",
        ],
    }
    if debug_enabled:
        details["endpoint"] = url
        details["method_1_status"] = resp.status_code
        details["method_3_response"] = resp.text[:200]
    emit_output(details)
    sys.exit(1)


@cli.command()
@click.option("--start", "-s", default=0, help="Start index (0-based)")
@click.option("--amount", "-n", default=25, help="Number of entries to fetch")
@click.option("--all", "fetch_all", is_flag=True, help="Fetch all log entries")
@click.option("--output", "-o", type=click.Path(), help="Output file path")
@click.pass_context
def logs(ctx, start: int, amount: int, fetch_all: bool, output: str):
    """Download and display alarm logs."""
    client = get_client_from_ctx(ctx)
    
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        if fetch_all:
            all_logs = []
            batch_size = 100
            offset = 0
            while True:
                batch = client.get_alarm_logs(start=offset, amount=batch_size)
                all_logs.extend(batch)
                if len(batch) < batch_size:
                    break
                offset += batch_size
            log_entries = all_logs
        else:
            log_entries = client.get_alarm_logs(start=start, amount=amount)

        if not log_entries:
            emit_output([])
            return

        if output:
            with open(output, "w") as f:
                f.write(json.dumps(log_entries, indent=2, default=str))
            emit_output({"ok": True, "saved": len(log_entries), "output": output})
        else:
            emit_output(log_entries)

    except AuthenticationError as e:
        emit_error(f"Auth error: {e}")
    except WoonVeiligError as e:
        emit_error(f"API error: {e}")
    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def status(ctx):
    """Show current alarm system status."""
    client = get_client_from_ctx(ctx)
    
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        alarm_status = client.get_alarm_status()
        emit_output(alarm_status)

    except AuthenticationError as e:
        emit_error(f"Auth error: {e}")
    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def devices(ctx):
    """List connected devices/sensors."""
    client = get_client_from_ctx(ctx)
    
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        device_list = client.get_devices()
        emit_output(device_list)

    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def info(ctx):
    """Show alarm system information and home details."""
    client = get_client_from_ctx(ctx)
    
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        system_info = client.get_alarm_system()
        home_info = client.get_home_details()

        emit_output({
            "alarm_system": system_info,
            "home_details": home_info,
        })

    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def token_info(ctx):
    """Show stored token information."""
    client = get_client_from_ctx(ctx)
    
    if not client.is_authenticated:
        emit_output({"ok": True, "message": "No stored token found. Run 'login' first."})
        return

    from datetime import datetime
    expiry_str = "unknown"
    if client.token_expiry:
        expiry_dt = datetime.fromtimestamp(client.token_expiry)
        remaining = client.token_expiry - __import__("time").time()
        if remaining > 0:
            expiry_str = f"{expiry_dt.strftime('%Y-%m-%d %H:%M:%S')} ({int(remaining)}s remaining)"
        else:
            expiry_str = f"EXPIRED at {expiry_dt.strftime('%Y-%m-%d %H:%M:%S')}"

    debug_enabled = ctx.obj.get("debug", False)
    if debug_enabled:
        token_line = f"{client.access_token[:20]}...{client.access_token[-10:] if client.access_token else 'N/A'}"
        token_path_line = client.token_file
    else:
        token_line = "hidden (use --debug to show)"
        token_path_line = "hidden (use --debug to show)"

    emit_output(
        {
            "token_file": token_path_line,
            "access_token": token_line,
            "refresh_token": "Present" if client.refresh_token else "None",
            "expiry": expiry_str,
        }
    )


@cli.command()
@click.option("--mode", type=click.Choice(["home", "away"], case_sensitive=False), required=True)
@click.pass_context
def arm(ctx, mode: str):
    """Arm the alarm system in home or away mode."""
    client = get_client_from_ctx(ctx)
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        result = client.set_alarm_mode(mode.lower())
        emit_output({"ok": True, "action": "arm", "mode": mode.lower(), "result": result})
    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def disarm(ctx):
    """Disarm the alarm system."""
    client = get_client_from_ctx(ctx)
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        result = client.set_alarm_mode("disarm")
        emit_output({"ok": True, "action": "disarm", "result": result})
    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def residents(ctx):
    """List configured residents/users."""
    client = get_client_from_ctx(ctx)
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        resident_list = client.get_residents()
        emit_output(resident_list)
    except Exception as e:
        emit_error(f"Error: {e}")


@cli.command()
@click.pass_context
def contacts(ctx):
    """List emergency contacts from the address book."""
    client = get_client_from_ctx(ctx)
    if not client.is_authenticated:
        emit_error("Not authenticated. Run 'login' first.")

    try:
        contact_list = client.get_contacts()

        # API often wraps contacts as {"contactPersons": [...]}.
        if isinstance(contact_list, dict) and isinstance(contact_list.get("contactPersons"), list):
            normalized_contacts = contact_list["contactPersons"]
        else:
            normalized_contacts = contact_list

        emit_output(normalized_contacts)
    except Exception as e:
        emit_error(f"Error: {e}")


if __name__ == "__main__":
    cli()
