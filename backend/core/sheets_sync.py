"""
Google Sheets lead import, run once a minute for each company.
Moved here from server.py so that it can run for every company.
"""
import asyncio
import logging
import os
import uuid
from datetime import datetime, timezone

from core.database import db as sync_db
from core.tenancy import SAAS_MODE

logger = logging.getLogger(__name__)


async def sheets_auto_sync_loop():
    """Background task: check connected sheets for new rows every 60 seconds"""
    while True:
        try:
            await asyncio.sleep(60)
            if SAAS_MODE:
                from core.platform import for_each_company
                await for_each_company(sync_connected_sheets, any_module=("sales_crm", "marketing"), full_access_only=True)
            else:
                await sync_connected_sheets()
        except Exception as e:
            logger.warning(f"Auto-sync loop error: {e}")


async def sync_connected_sheets():
    """One pass for the current company."""
    # Get all auto-sync configs that are enabled
    configs = await sync_db.sheets_auto_sync.find({"enabled": True}, {"_id": 0}).to_list(50)

    for config in configs:
        user_id = config.get("user_id")
        if not user_id:
            continue

        # Get connected sheets for this user
        connected = await sync_db.connected_sheets.find({"user_id": user_id}, {"_id": 0}).to_list(50)
        if not connected:
            continue

        # Get Google credentials
        token_doc = await sync_db.google_sheets_tokens.find_one({"user_id": user_id}, {"_id": 0})
        if not token_doc:
            continue

        try:
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build

            # Use the client_id/secret saved on the token itself (set at
            # OAuth-issue time from the DB-saved credentials, falling back
            # to env vars only for old tokens issued before that existed)
            # rather than reading os.environ directly, so a Super Admin
            # rotating credentials via the app doesn't strand existing
            # tokens on the old client.
            creds = Credentials(
                token=token_doc.get("access_token"),
                refresh_token=token_doc.get("refresh_token"),
                token_uri="https://oauth2.googleapis.com/token",
                client_id=token_doc.get("client_id") or os.environ.get("GOOGLE_SHEETS_CLIENT_ID"),
                client_secret=token_doc.get("client_secret") or os.environ.get("GOOGLE_SHEETS_CLIENT_SECRET")
            )

            service = build('sheets', 'v4', credentials=creds)

            for sheet_doc in connected:
                sid = sheet_doc.get("spreadsheet_id")
                tab_configs = list(sheet_doc.get("tab_configs", []))
                old_row_counts = sheet_doc.get("tab_row_counts", {})
                new_row_counts = {}
                new_leads_total = 0
                known_tab_names = {tc.get("tab_name") for tc in tab_configs}

                # Discover new tabs
                try:
                    meta = service.spreadsheets().get(spreadsheetId=sid).execute()
                    all_sheet_tabs = [s["properties"]["title"] for s in meta.get("sheets", [])]
                except:
                    all_sheet_tabs = list(known_tab_names)

                for tab_title in all_sheet_tabs:
                    if tab_title not in known_tab_names:
                        try:
                            result = service.spreadsheets().values().get(
                                spreadsheetId=sid, range=f"'{tab_title}'!1:1"
                            ).execute()
                            headers = result.get('values', [[]])[0]
                            if not headers:
                                continue
                            auto_mapping = {}
                            field_keywords = {
                                "name": ["name", "client", "customer", "lead name", "full name", "client name"],
                                "phone": ["phone", "mobile", "contact", "number", "cell", "tel"],
                                "email": ["email", "mail", "e-mail"],
                                "city": ["city", "location", "area", "place"],
                                "budget": ["budget", "amount", "value", "price"],
                                "notes": ["notes", "remarks", "comment", "description", "requirement"],
                            }
                            for col_idx, header in enumerate(headers):
                                header_lower = header.strip().lower()
                                col_letter = chr(65 + col_idx) if col_idx < 26 else chr(64 + col_idx // 26) + chr(65 + col_idx % 26)
                                for field_name, keywords in field_keywords.items():
                                    if any(kw in header_lower for kw in keywords):
                                        if field_name not in auto_mapping.values():
                                            auto_mapping[col_letter] = field_name
                                        break
                                else:
                                    if header.strip():
                                        auto_mapping[col_letter] = header.strip().lower().replace(" ", "_")
                            if auto_mapping:
                                tab_configs.append({"tab_name": tab_title, "column_mapping": auto_mapping, "auto_discovered": True})
                                known_tab_names.add(tab_title)
                                logger.info(f"Auto-sync: Discovered new tab '{tab_title}'")
                        except:
                            continue

                for tc in tab_configs:
                    tab_name = tc.get("tab_name")
                    col_mapping = tc.get("column_mapping", {})
                    old_count = old_row_counts.get(tab_name, 0)
                    # Track phones already inserted in this auto-sync pass
                    seen_phones_in_run: set[str] = set()

                    try:
                        result = service.spreadsheets().values().get(
                            spreadsheetId=sid, range=f"'{tab_name}'"
                        ).execute()
                    except:
                        new_row_counts[tab_name] = old_count
                        continue

                    values = result.get('values', [])
                    if len(values) < 2:
                        new_row_counts[tab_name] = 0
                        continue

                    all_data = values[1:]
                    current_count = len(all_data)
                    new_row_counts[tab_name] = current_count

                    if current_count <= old_count:
                        continue

                    new_rows = all_data[old_count:]
                    source_name = tab_name.lower().replace(" ", "_").replace("-", "_")

                    for row in new_rows:
                        lead_data = {
                            "lead_id": f"lead_{uuid.uuid4().hex[:12]}",
                            "source": source_name,
                            "source_display": tab_name,
                            "stage_type": "pre_sales",
                            "current_stage_id": "stg_new_lead",
                            "created_at": datetime.now(timezone.utc).isoformat(),
                            "imported_from_sheet": sid,
                            "auto_synced": True,
                            "custom_fields": {}
                        }

                        for col_letter, field_name in col_mapping.items():
                            if not field_name or field_name == '_skip':
                                continue
                            col_idx = ord(col_letter[0]) - 65
                            if len(col_letter) > 1:
                                col_idx = 26 + ord(col_letter[1]) - 65
                            if col_idx < len(row):
                                value = str(row[col_idx]).strip() if row[col_idx] else ""
                                if field_name in ["name", "phone", "email", "city", "budget", "notes", "address", "state"]:
                                    lead_data[field_name] = value
                                else:
                                    lead_data["custom_fields"][field_name] = value


                        if not lead_data.get("name") and not lead_data.get("phone"):
                            continue
                        # Country-code-tolerant + in-batch dedup
                        from routes.crm import normalize_phone, find_existing_lead_by_phone
                        phone_raw = lead_data.get("phone") or ""
                        phone_norm = normalize_phone(phone_raw)
                        if phone_norm:
                            if phone_norm in seen_phones_in_run:
                                continue
                            existing = await find_existing_lead_by_phone(sync_db, phone_raw)
                            if existing:
                                continue
                            seen_phones_in_run.add(phone_norm)
                            lead_data["phone_normalized"] = phone_norm

                        # Auto-assign via round-robin
                        from routes.crm import assign_lead_to_next_user
                        rr_user_id = await assign_lead_to_next_user("pre_sales")
                        if rr_user_id:
                            rr_user = await sync_db.users.find_one({"user_id": rr_user_id}, {"_id": 0})
                            lead_data["assigned_to"] = rr_user_id
                            lead_data["assigned_to_name"] = rr_user.get("name") if rr_user else None

                        await sync_db.leads.insert_one(lead_data)
                        new_leads_total += 1

                # Update row counts + tab_configs (with newly discovered tabs)
                await sync_db.connected_sheets.update_one(
                    {"spreadsheet_id": sid, "user_id": user_id},
                    {"$set": {
                        "tab_configs": tab_configs,
                        "tab_row_counts": new_row_counts,
                        "last_synced": datetime.now(timezone.utc).isoformat()
                    }}
                )

                if new_leads_total > 0:
                    logger.info(f"Auto-sync: {new_leads_total} new leads from sheet {sid}")
        except Exception as e:
            logger.warning(f"Auto-sync error for user {user_id}: {e}")
