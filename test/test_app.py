import os
import re
import time
import tempfile
import unittest
from unittest import mock

from app import create_app
from db import calculate_fare


class CamiguinCentricRidersClubTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_riders.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DB_PATH": self.db_path,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    def _create_active_rider(self, name="Test Rider Jun", phone="09171112233", bike_model="Honda Click 125i"):
        from db import get_connection, register_rider
        conn = get_connection(self.db_path)
        try:
            rid = register_rider(conn, name=name, phone=phone, password="password123", bike_model=bike_model, plate_number="CCRC-99")
            conn.execute("UPDATE riders SET status = 'active', is_online = 1 WHERE id = ?", (rid,))
            conn.commit()
            return rid
        finally:
            conn.close()

    def _as_rider(self, rider_id):
        """Log the shared test client in as this rider (server session, not request body)."""
        with self.client.session_transaction() as sess:
            sess["rider_id"] = rider_id

    def _as_no_rider(self):
        with self.client.session_transaction() as sess:
            sess.pop("rider_id", None)

    def _create_customer(self, name="Registered Passenger Maria", phone="09183334455", password="custpassword123"):
        from db import get_connection, register_customer
        conn = get_connection(self.db_path)
        try:
            c = register_customer(conn, name=name, phone=phone, password=password)
            conn.commit()
            return c["id"]
        finally:
            conn.close()

    def test_pwa_endpoints(self):
        # 1. Manifest
        m_resp = self.client.get("/manifest.webmanifest")
        self.assertEqual(m_resp.status_code, 200)
        data = m_resp.get_json()
        self.assertIn("Camiguin Centric Riders Club", data["name"])
        self.assertEqual(data["display"], "standalone")

        # 2. Service Worker v2
        sw_resp = self.client.get("/sw.js")
        self.assertEqual(sw_resp.status_code, 200)
        self.assertIn("ccrc-pwa-v2", sw_resp.get_data(as_text=True))

        # 3. Offline fallback in English
        off_resp = self.client.get("/offline")
        self.assertEqual(off_resp.status_code, 200)
        self.assertIn("No Internet Connection", off_resp.get_data(as_text=True))

    def test_official_fare_matrix_calculations(self):
        # Test exact Official Camiguin CRC Fare Matrix values
        settings = {
            "base_fare": "40.0",
            "base_km": "2.0",
            "per_km_rate": "18.0",
            "min_fare": "40.0",
            "pabili_service_fee": "20.0",
            "pasugo_service_fee": "20.0",
            "queuing_fee": "30.0",
            "extra_store_fee": "20.0",
            "bulky_order_fee": "20.0",
            "hinterland_fee": "30.0",
        }

        # 1 KM -> 40
        f1, _, _ = calculate_fare(1.0, "pahatud", settings)
        self.assertEqual(f1, 40.0)

        # 2 KMS -> 40
        f2, _, _ = calculate_fare(2.0, "pahatud", settings)
        self.assertEqual(f2, 40.0)

        # 3 KMS -> 58
        f3, _, _ = calculate_fare(3.0, "pahatud", settings)
        self.assertEqual(f3, 58.0)

        # 4 KMS -> 76
        f4, _, _ = calculate_fare(4.0, "pahatud", settings)
        self.assertEqual(f4, 76.0)

        # 5 KMS -> 94
        f5, _, _ = calculate_fare(5.0, "pahatud", settings)
        self.assertEqual(f5, 94.0)

        # 10 KMS -> 184
        f10, _, _ = calculate_fare(10.0, "pahatud", settings)
        self.assertEqual(f10, 184.0)

        # 15 KMS -> 274
        f15, _, _ = calculate_fare(15.0, "pahatud", settings)
        self.assertEqual(f15, 274.0)

        # 20 KMS -> 364
        f20, _, _ = calculate_fare(20.0, "pahatud", settings)
        self.assertEqual(f20, 364.0)

        # 25 KMS -> 454
        f25, _, _ = calculate_fare(25.0, "pahatud", settings)
        self.assertEqual(f25, 454.0)

        # 30 KMS -> 544
        f30, _, _ = calculate_fare(30.0, "pahatud", settings)
        self.assertEqual(f30, 544.0)

    def test_fare_matrix_surcharges(self):
        settings = {
            "base_fare": "40.0",
            "base_km": "2.0",
            "per_km_rate": "18.0",
            "min_fare": "40.0",
            "pabili_service_fee": "20.0",
            "pasugo_service_fee": "20.0",
            "queuing_fee": "30.0",
            "extra_store_fee": "20.0",
            "bulky_order_fee": "20.0",
            "hinterland_fee": "30.0",
        }

        # Pasugo/Pabili (+₱20 on top of meter)
        pabili_fare, _, _ = calculate_fare(2.0, "pabili", settings)
        self.assertEqual(pabili_fare, 60.0)  # 40 + 20

        # Large Store / Supermarket Queuing (+₱30)
        store_fare, _, _ = calculate_fare(2.0, "pabili", settings, is_large_store=True)
        self.assertEqual(store_fare, 90.0)  # 40 + 20 + 30

        # Additional Store Stops (+₱20 per store)
        multi_fare, _, _ = calculate_fare(2.0, "pabili", settings, extra_stores_count=2)
        self.assertEqual(multi_fare, 100.0)  # 40 + 20 + 40

        # Bulky orders / orders reaching ₱2,000 (+₱20)
        bulky_fare, _, _ = calculate_fare(2.0, "pabili", settings, is_bulky_or_high_value=True)
        self.assertEqual(bulky_fare, 80.0)  # 40 + 20 + 20

        # Hinterland / Mountain Route (+₱30)
        hinterland_fare, _, _ = calculate_fare(2.0, "pahatud", settings, is_hinterland=True)
        self.assertEqual(hinterland_fare, 70.0)  # 40 + 30

    def test_customer_home_and_fare_estimate(self):
        # Home view in English
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Camiguin Centric Riders Club", html)
        self.assertIn("Passenger", html)
        self.assertIn("Errand", html)
        self.assertIn("Pabili", html)
        self.assertIn("Port &amp; Bills", html)
        self.assertIn("Official Camiguin CRC Fare Matrix", html)

        # Fare estimate API
        est_resp = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.2483,
                "pickup_lng": 124.6975,
                "dropoff_lat": 9.2553,
                "dropoff_lng": 124.6468,
                "service_type": "pahatud",
            },
        )
        self.assertEqual(est_resp.status_code, 200)
        data = est_resp.get_json()
        self.assertIn("fare_amount", data)
        self.assertTrue(data["fare_amount"] >= 40.0)
        self.assertTrue(data["estimated_km"] > 0)
        self.assertIn("breakdown", data)

    def test_hinterland_auto_detection_and_fare(self):
        # Auto-detection from address keyword
        est_resp = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.248,
                "pickup_lng": 124.745,
                "dropoff_lat": 9.215,
                "dropoff_lng": 124.718,
                "service_type": "pahatud",
                "dropoff_address": "Soro-soro, Mambajao",
            },
        )
        self.assertEqual(est_resp.status_code, 200)
        data = est_resp.get_json()
        self.assertEqual(data["breakdown"]["hinterland_fee"], 30.0)

        # Booking creation auto-tagging
        b_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Test Mountain Passenger",
                "customer_phone": "09171234567",
                "pickup_address": "Poblacion, Mambajao",
                "dropoff_address": "Katibawasan Falls",
                "item_notes": "",
            },
        )
        self.assertEqual(b_resp.status_code, 201)
        b_json = b_resp.get_json()
        self.assertEqual(b_json["breakdown"]["hinterland_fee"], 30.0)
        self.assertIn("[🏔️ Hinterland / Bukid Route +₱30]", b_json["booking"]["item_notes"])

    def test_booking_creation_for_different_services(self):
        # 1. Passenger Ride
        p_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Maria Santos",
                "customer_phone": "09171234567",
                "pickup_address": "Balbagon Port",
                "pickup_lat": 9.2561,
                "pickup_lng": 124.7175,
                "dropoff_address": "Paras Beach Resort, Yumbing",
                "dropoff_lat": 9.2553,
                "dropoff_lng": 124.6468,
            },
        )
        self.assertEqual(p_resp.status_code, 201)
        b_data = p_resp.get_json()["booking"]
        self.assertEqual(b_data["service_type"], "pahatud")
        self.assertEqual(b_data["status"], "broadcast")
        self.assertTrue(b_data["booking_code"].startswith("CCRC-"))

        # 2. Pabili Errand with Budget & Shopping List & Large Store
        b_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pabili",
                "customer_name": "Jerome Visitor",
                "customer_phone": "09187654321",
                "pickup_address": "Gaisano Camiguin",
                "pickup_lat": 9.2483,
                "pickup_lng": 124.6975,
                "dropoff_address": "Balyali Resort, Yumbing",
                "dropoff_lat": 9.2588,
                "dropoff_lng": 124.6432,
                "item_notes": "1 whole Roast Chicken, 5 rice cakes, 1L Juice",
                "estimated_budget": 500,
                "is_large_store": True,
            },
        )
        self.assertEqual(b_resp.status_code, 201)
        pabili_booking = b_resp.get_json()["booking"]
        self.assertEqual(pabili_booking["service_type"], "pabili")
        self.assertEqual(pabili_booking["estimated_budget"], 500.0)
        self.assertIn("Roast Chicken", pabili_booking["item_notes"])

    def test_rider_flow_dispatch_atomic_accept_and_gps_tracking(self):
        # Setup 2 active riders
        r1_id = self._create_active_rider(name="Kuya Jun (President)", phone="09171110001", bike_model="Honda Click 125i")
        r2_id = self._create_active_rider(name="Kuya Mark (VP Operations)", phone="09171110002", bike_model="Yamaha NMAX 155")

        # 1. Create a broadcast booking
        create_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pasugo",
                "customer_name": "Rochelle Tourist",
                "customer_phone": "09199998888",
                "pickup_address": "Benoni Port",
                "pickup_lat": 9.1306,
                "pickup_lng": 124.7937,
                "dropoff_address": "Mambajao Central Plaza",
                "dropoff_lat": 9.2483,
                "dropoff_lng": 124.6975,
                "item_notes": "Important travel documents envelope",
            },
        )
        booking = create_resp.get_json()["booking"]
        booking_id = booking["id"]
        code = booking["booking_code"]

        # 2. Check available jobs feed
        self._as_rider(r1_id)
        feed_resp = self.client.get("/api/rider/available-jobs")
        self.assertEqual(feed_resp.status_code, 200)
        jobs = feed_resp.get_json()["jobs"]
        self.assertTrue(any(j["id"] == booking_id for j in jobs))

        # 3. Rider 1 accepts the booking atomically
        self._as_rider(r1_id)
        accept_resp = self.client.post(
            f"/api/bookings/{booking_id}/accept",
            json={"rider_id": r1_id},
        )
        self.assertEqual(accept_resp.status_code, 200)
        self.assertTrue(accept_resp.get_json()["success"])

        # 4. Rider 2 tries to accept same booking -> should receive 409 Conflict
        self._as_rider(r2_id)
        second_accept = self.client.post(
            f"/api/bookings/{booking_id}/accept",
            json={"rider_id": r2_id},
        )
        self.assertEqual(second_accept.status_code, 409)
        self.assertIn("already been claimed", second_accept.get_json()["error"])

        # 5. Rider 1 streams GPS coordinates while heading to pickup
        self._as_rider(r1_id)
        gps_resp = self.client.post(
            "/api/rider/location",
            json={
                "rider_id": r1_id,
                "lat": 9.1500,
                "lng": 124.7800,
                "speed": 35.0,
                "heading": 120.0,
                "booking_id": booking_id,
            },
        )
        self.assertEqual(gps_resp.status_code, 200)

        # 6. Customer live tracking view & API
        track_html = self.client.get(f"/track/{code}").get_data(as_text=True)
        self.assertIn("Kuya Jun", track_html)
        self.assertIn(code, track_html)

        track_api = self.client.get(f"/api/bookings/track/{code}")
        self.assertEqual(track_api.status_code, 200)
        track_data = track_api.get_json()
        self.assertEqual(track_data["booking"]["status"], "accepted")
        self.assertEqual(track_data["booking"]["rider_name"], "Kuya Jun (President)")
        self.assertEqual(track_data["booking"]["rider_lat"], 9.1500)
        self.assertTrue(len(track_data["trail"]) >= 1)

        # 7. Rider progresses status to in_progress -> completed
        self._as_no_rider()
        denied = self.client.post(f"/api/bookings/{booking_id}/status", json={"status": "completed"})
        self.assertEqual(denied.status_code, 403)  # anonymous callers cannot change a booking
        self._as_rider(r2_id)
        denied2 = self.client.post(f"/api/bookings/{booking_id}/status", json={"status": "completed"})
        self.assertEqual(denied2.status_code, 403)  # a different rider cannot either
        self._as_rider(r1_id)
        prog_resp = self.client.post(
            f"/api/bookings/{booking_id}/status",
            json={"status": "in_progress"},
        )
        self.assertEqual(prog_resp.status_code, 200)

        # Upload store receipt photo
        sample_receipt_b64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
        rcpt_resp = self.client.post(
            f"/api/bookings/{booking_id}/receipt",
            json={"receipt_image": sample_receipt_b64},
        )
        self.assertEqual(rcpt_resp.status_code, 200)
        self.assertTrue(rcpt_resp.get_json()["success"])
        self.assertIn("/media/receipt_", rcpt_resp.get_json()["receipt_url"])

        comp_resp = self.client.post(
            f"/api/bookings/{booking_id}/status",
            json={"status": "completed"},
        )
        self.assertEqual(comp_resp.status_code, 200)

        # Verify completed status and receipt URL on customer tracking
        final_track = self.client.get(f"/api/bookings/track/{code}").get_json()["booking"]
        self.assertEqual(final_track["status"], "completed")
        self.assertEqual(final_track["receipt_url"], rcpt_resp.get_json()["receipt_url"])

        track_html_resp = self.client.get(f"/track/{code}")
        self.assertEqual(track_html_resp.status_code, 200)
        t_page = track_html_resp.get_data(as_text=True)
        self.assertIn("Back to Dashboard", t_page)
        self.assertIn("Delivered! Thank you for using CCRC", t_page)

    def test_rider_registration_and_login(self):
        # Register new rider
        reg_resp = self.client.post(
            "/api/rider/register",
            json={
                "name": "Kuya Dodong",
                "phone": "09170001122",
                "password": "ridersecret",
                "license_no": "DL-CCRC-101",
                "bike_model": "Honda ADV 160",
                "plate_number": "CCRC-99",
                "municipality": "Mambajao",
            },
        )
        self.assertEqual(reg_resp.status_code, 201)
        reg_data = reg_resp.get_json()
        self.assertTrue(reg_data["success"])
        self.assertTrue(reg_data["pending"])
        self.assertEqual(reg_data["rider"]["status"], "pending")
        self.assertEqual(reg_data["rider"]["is_online"], 0)
        rider_id = reg_data["rider"]["id"]

        # Duplicate registration should return 409
        dup_resp = self.client.post(
            "/api/rider/register",
            json={
                "name": "Kuya Dodong",
                "phone": "09170001122",
                "password": "ridersecret",
                "license_no": "DL-CCRC-101",
                "bike_model": "Honda ADV 160",
                "plate_number": "CCRC-99",
            },
        )
        self.assertEqual(dup_resp.status_code, 409)

        # Login while pending must be BLOCKED with 403
        log_pending = self.client.post(
            "/api/rider/login",
            json={"phone": "09170001122", "password": "ridersecret"},
        )
        self.assertEqual(log_pending.status_code, 403)
        self.assertTrue(log_pending.get_json().get("pending"))
        self.assertIn("PENDING APPROVAL", log_pending.get_json().get("error", ""))

        # Admin in-person approval via /api/admin/riders/<id>/status
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        appr_resp = self.client.post(
            f"/api/admin/riders/{rider_id}/status",
            json={"status": "active"},
        )
        self.assertEqual(appr_resp.status_code, 200)

        # Now verified rider can successfully login
        log_resp = self.client.post(
            "/api/rider/login",
            json={"phone": "09170001122", "password": "ridersecret"},
        )
        self.assertEqual(log_resp.status_code, 200)
        self.assertTrue(log_resp.get_json()["success"])
        self.assertEqual(log_resp.get_json()["rider"]["status"], "active")
        self.assertEqual(log_resp.get_json()["rider"]["is_online"], 1)

    def test_admin_view_and_settings(self):
        r_id = self._create_active_rider(name="Registered Rider Cardo", phone="09173334455")
        c_id = self._create_customer(name="Registered Passenger Maria", phone="09183334455")

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        admin_resp = self.client.get("/admin")
        self.assertEqual(admin_resp.status_code, 200)
        html = admin_resp.get_data(as_text=True)
        self.assertIn("Club Dispatch &amp; Admin Panel", html)
        self.assertIn("Registered Rider Cardo", html)
        self.assertIn("Registered Passenger Maria", html)

        # Test Admin Delete Rider
        del_rider_resp = self.client.post(f"/api/admin/riders/{r_id}/delete")
        self.assertEqual(del_rider_resp.status_code, 200)
        self.assertTrue(del_rider_resp.get_json()["success"])

        # Test Admin Delete Customer
        del_cust_resp = self.client.post(f"/api/admin/customers/{c_id}/delete")
        self.assertEqual(del_cust_resp.status_code, 200)
        self.assertTrue(del_cust_resp.get_json()["success"])

        # Verify they are gone from database
        admin_resp2 = self.client.get("/admin")
        html2 = admin_resp2.get_data(as_text=True)
        self.assertNotIn("Registered Rider Cardo", html2)
        self.assertNotIn("Registered Passenger Maria", html2)

        # Update settings
        set_resp = self.client.post(
            "/api/admin/settings",
            json={
                "base_fare": 45,
                "per_km_rate": 18,
                "hotline": "0917 999 8877",
            },
        )
        self.assertEqual(set_resp.status_code, 200)
        settings = set_resp.get_json()["settings"]
        self.assertEqual(settings["base_fare"], "45")
        self.assertEqual(settings["per_km_rate"], "18")

    @mock.patch("urllib.request.urlopen")
    def test_typed_address_geocoding_baylao_to_jollibee(self, mock_urlopen):
        # Make the test independent of the internet: pretend the online road router (OSRM)
        # answers with a 1.82 km road route, so we test our geocoding + fare logic only.
        import json as _json
        import urllib.error
        import db as _db

        _db._ROAD_ROUTE_CACHE.clear()

        class _FakeResp:
            def __init__(self, payload):
                self._payload = payload

            def read(self):
                return _json.dumps(self._payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def _fake_urlopen(req, *args, **kwargs):
            url = getattr(req, "full_url", str(req))
            if "osrm" in url:
                return _FakeResp({
                    "code": "Ok",
                    "routes": [{"distance": 1820.0,
                                "geometry": {"coordinates": [[124.69541, 9.24956], [124.7165, 9.2496]]}}],
                })
            raise urllib.error.URLError("offline in tests")

        mock_urlopen.side_effect = _fake_urlopen

        # User scenario: Pickup "Baylao", Dropoff "Jollibee"
        # Actual road distance along Camiguin roads is ~1.82 km (within 1-2 km base tariff)
        # In Camiguin CRC Fare matrix (1-2 km = 40.00), fare should be 40.00
        est_resp = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_address": "Baylao",
                "dropoff_address": "Jollibee",
                "service_type": "pahatud",
            },
        )
        self.assertEqual(est_resp.status_code, 200)
        est_data = est_resp.get_json()
        self.assertGreater(est_data["estimated_km"], 1.0)
        self.assertLessEqual(est_data["estimated_km"], 2.2)
        self.assertEqual(est_data["fare_amount"], 40.0)
        self.assertIsNotNone(est_data["resolved_pickup"])
        self.assertIsNotNone(est_data["resolved_dropoff"])

        # Also verify booking creation with typed text
        book_resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Maria Santos",
                "customer_phone": "09171234567",
                "service_type": "pahatud",
                "pickup_address": "Baylao, Mambajao",
                "dropoff_address": "Jollibee Camiguin",
            },
        )
        self.assertEqual(book_resp.status_code, 201)
        booking = book_resp.get_json()["booking"]
        self.assertEqual(booking["fare_amount"], 40.0)
        self.assertIsNotNone(booking["pickup_lat"])
        self.assertIsNotNone(booking["dropoff_lat"])

    def test_road_distance_routing_and_client_override(self):
        # Test passing exact road distance from OSRM
        est_resp = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_address": "Baylao",
                "dropoff_address": "Jollibee",
                "service_type": "pahatud",
                "road_km": 1.82,
            },
        )
        self.assertEqual(est_resp.status_code, 200)
        est_data = est_resp.get_json()
        self.assertEqual(est_data["estimated_km"], 1.82)
        self.assertEqual(est_data["fare_amount"], 40.0)

        # Longer road distance: 5.5 km
        # Base 2 km = 40, extra 3.5 km * 18 = 63 -> 103.0
        est_resp2 = self.client.post(
            "/api/fare-estimate",
            json={
                "service_type": "pahatud",
                "road_km": 5.5,
                "pickup_address": "Baylao",
                "dropoff_address": "Agoho",
            },
        )
        self.assertEqual(est_resp2.status_code, 200)
        est2_data = est_resp2.get_json()
        self.assertEqual(est2_data["fare_amount"], 103.0)

    def test_camiguin_places_search_api(self):
        # 1. Search stores & pharmacies
        resp = self.client.get("/api/places/search?q=mercury")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertGreater(len(data["places"]), 0)
        self.assertIn("Mercury Drug", data["places"][0]["name"])

        # 2. Search barangays
        b_resp = self.client.get("/api/places/search?q=baylao")
        self.assertEqual(b_resp.status_code, 200)
        b_data = b_resp.get_json()
        self.assertGreater(len(b_data["places"]), 0)
        self.assertIn("Baylao", b_data["places"][0]["name"])

        # 3. Search streets
        s_resp = self.client.get("/api/places/search?q=rizal")
        self.assertEqual(s_resp.status_code, 200)
        s_data = s_resp.get_json()
        self.assertGreater(len(s_data["places"]), 0)

        # 4. Check all places list
        all_resp = self.client.get("/api/places/all")
        self.assertEqual(all_resp.status_code, 200)
        all_data = all_resp.get_json()
        self.assertGreater(len(all_data["places"]), 100)

    def test_promo_codes_and_scheduled_bookings(self):
        # Promo codes are OFF by default; switch them on just for this test of the optional feature
        self.app.config["PROMOS_ENABLED"] = True
        # Validate starter promo WELCOME20 on fare 100
        val_resp = self.client.post(
            "/api/promo/validate",
            json={"code": "WELCOME20", "fare_amount": 100.0},
        )
        self.assertEqual(val_resp.status_code, 200)
        val_data = val_resp.get_json()
        self.assertTrue(val_data["success"])
        self.assertEqual(val_data["promo"]["discount_amount"], 20.0)
        self.assertEqual(val_data["promo"]["new_fare"], 80.0)

        # Booking with GCash, Promo, and Schedule
        book_resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Ana Reyes",
                "customer_phone": "09181112233",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "White Island Jump-off",
                "service_type": "pahatud",
                "payment_method": "gcash",
                "promo_code": "WELCOME20",
                "scheduled_at": "2026-11-20T08:30:00",
            },
        )
        self.assertEqual(book_resp.status_code, 201)
        booking = book_resp.get_json()["booking"]
        self.assertEqual(booking["payment_method"], "gcash")
        self.assertEqual(booking["promo_code"], "WELCOME20")
        self.assertEqual(booking["scheduled_at"], "2026-11-20T08:30:00")

    def test_tour_packages_and_reviews_api(self):
        r_id = self._create_active_rider(name="Review Rider Jun", phone="09177771122")
        tours_resp = self.client.get("/api/tour-packages")
        self.assertEqual(tours_resp.status_code, 200)
        packages = tours_resp.get_json()["packages"]
        self.assertGreaterEqual(len(packages), 4)

        # A review without a completed trip must be refused
        bad_rev = self.client.post("/api/reviews", json={"rider_id": r_id, "rating": 1, "comment": "fake"})
        self.assertEqual(bad_rev.status_code, 403)

        # Complete a real trip first: customer books, assigned rider accepts and completes
        bk = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Tourist Juan",
                "customer_phone": "09175550101",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Mambajao Public Market",
                "service_type": "pahatud",
            },
        ).get_json()["booking"]
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        self.assertEqual(
            self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "completed"}).status_code, 200
        )
        self._as_no_rider()  # back to the passenger

        # Submit review
        rev_resp = self.client.post(
            "/api/reviews",
            json={
                "booking_id": bk["id"],
                "rider_id": r_id,
                "rating": 5,
                "customer_name": "Tourist Juan",
                "comment": "Very safe and scenic ride around Camiguin!",
            },
        )
        self.assertEqual(rev_resp.status_code, 201)
        rev = rev_resp.get_json()["review"]
        self.assertEqual(rev["rating"], 5)

    def test_customer_active_booking_retrieval(self):
        # 1. Customer creates booking
        book_resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Test Passenger",
                "customer_phone": "09995554433",
                "service_type": "pahatud",
                "pickup_address": "Balbagon, Mambajao",
                "dropoff_address": "Benoni Port",
            },
        )
        self.assertEqual(book_resp.status_code, 201)
        b = book_resp.get_json()["booking"]
        code = b["booking_code"]

        # 2. Check active booking via /api/customer/active-booking?code=...
        act_resp = self.client.get(f"/api/customer/active-booking?code={code}")
        self.assertEqual(act_resp.status_code, 200)
        act_data = act_resp.get_json()
        self.assertTrue(act_data["active"])
        self.assertEqual(act_data["booking"]["booking_code"], code)

        # 3. Check active booking via customer phone
        phone_resp = self.client.get(f"/api/customer/active-booking?phone=09995554433")
        self.assertEqual(phone_resp.status_code, 200)
        phone_data = phone_resp.get_json()
        self.assertTrue(phone_data["active"])
        self.assertEqual(phone_data["booking"]["booking_code"], code)

        # 4. Check index page renders active booking card
        idx_resp = self.client.get("/")
        self.assertEqual(idx_resp.status_code, 200)
        self.assertIn(code, idx_resp.get_data(as_text=True))
        self.assertIn("Active Island Trip Detected", idx_resp.get_data(as_text=True))

    def test_customer_registration_and_login(self):
        # 1. Register a new customer
        reg_resp = self.client.post(
            "/api/customer/register",
            json={
                "name": "Maria Test Santos",
                "phone": "09179998877",
                "email": "maria@test.com",
                "avatar_base64": "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                "barangay": "Agoho, Mambajao",
                "password": "secretpassword123",
            },
        )
        self.assertEqual(reg_resp.status_code, 200)
        data = reg_resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["customer"]["is_verified"], 1)

        # 2. Check /api/customer/me
        me_resp = self.client.get("/api/customer/me")
        self.assertEqual(me_resp.status_code, 200)
        self.assertTrue(me_resp.get_json()["logged_in"])
        self.assertEqual(me_resp.get_json()["customer"]["phone"], "09179998877")

        # 3. Customer logout
        logout_resp = self.client.post("/api/customer/logout")
        self.assertEqual(logout_resp.status_code, 200)

        # 4. Log in with registered credentials
        login_resp = self.client.post(
            "/api/customer/login",
            json={
                "phone": "09179998877",
                "password": "secretpassword123",
            },
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertTrue(login_resp.get_json()["success"])

        # 5. Invalid password attempt
        bad_login = self.client.post(
            "/api/customer/login",
            json={
                "phone": "09179998877",
                "password": "wrongpassword",
            },
        )
        self.assertEqual(bad_login.status_code, 401)

    def test_transactions_ledger_for_customer_rider_and_admin(self):
        r_id = self._create_active_rider(name="Ledger Rider Cardo", phone="09176662233")

        # 1. Create a booking with instant customer verification
        book_resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Verified Passenger",
                "customer_phone": "09181112233",
                "customer_password": "mypassword123",
                "customer_barangay": "Yumbing, Catarman",
                "service_type": "pahatud",
                "pickup_address": "Yumbing, Catarman",
                "dropoff_address": "Mambajao Public Market",
            },
        )
        self.assertEqual(book_resp.status_code, 201)
        b = book_resp.get_json()["booking"]
        b_id = b["id"]
        b_code = b["booking_code"]

        # Verify broadcast booking contains customer verification badge info
        self._as_rider(r_id)
        avail_resp = self.client.get("/api/rider/available-jobs")
        self.assertEqual(avail_resp.status_code, 200)
        jobs = avail_resp.get_json()["jobs"]
        matching = [j for j in jobs if j["id"] == b_id]
        self.assertTrue(len(matching) > 0)
        self.assertEqual(matching[0]["customer_verified"], 1)

        # 2. Rider accepts booking
        accept_resp = self.client.post(f"/api/bookings/{b_id}/accept", json={"rider_id": r_id})
        self.assertEqual(accept_resp.status_code, 200)

        # 3. Rider completes booking
        comp_resp = self.client.post(f"/api/bookings/{b_id}/status", json={"status": "completed"})
        self.assertEqual(comp_resp.status_code, 200)

        # 4. Check rider transactions endpoint
        rider_txns_resp = self.client.get(f"/api/rider/transactions?rider_id={r_id}")
        self.assertEqual(rider_txns_resp.status_code, 200)
        tx_data = rider_txns_resp.get_json()
        self.assertTrue(tx_data["success"])
        self.assertTrue(tx_data["today_earnings"] > 0)
        matching_tx = [t for t in tx_data["transactions"] if t["booking_code"] == b_code]
        self.assertTrue(len(matching_tx) > 0)
        self.assertEqual(matching_tx[0]["status"], "completed")

        # 5. Check Admin transactions view
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        admin_html = admin_page.get_data(as_text=True)
        self.assertIn("Master Transactions Ledger", admin_html)
        self.assertIn(b_code, admin_html)
        self.assertIn("Registered Customers Directory", admin_html)

        # 6. Admin toggle customer verify
        cust_list_resp = self.client.get("/api/admin/transactions")
        self.assertEqual(cust_list_resp.status_code, 200)

        toggle_resp = self.client.post("/api/admin/customers/1/toggle-verify")
        self.assertEqual(toggle_resp.status_code, 200)
        self.assertTrue(toggle_resp.get_json()["success"])

    def test_unauthenticated_booking_blocked_in_production_mode(self):
        prod_app = create_app({"TESTING": False, "DB_PATH": self.db_path})
        client = prod_app.test_client()

        # Attempt to broadcast without sign in
        resp = client.post(
            "/api/bookings",
            json={
                "customer_name": "Unverified Passenger",
                "customer_phone": "09990001122",
                "service_type": "pahatud",
                "pickup_address": "Mambajao Public Market",
                "dropoff_address": "Agoho, Mambajao",
            },
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn("Kinahanglan mo-Sign In o mag-Register una", resp.get_json()["error"])

        # Broadcast with inline registration password succeeds
        resp2 = client.post(
            "/api/bookings",
            json={
                "customer_name": "Unverified Passenger",
                "customer_phone": "09990001122",
                "customer_password": "mypassword123",
                "customer_barangay": "Mambajao",
                "service_type": "pahatud",
                "pickup_address": "Mambajao Public Market",
                "dropoff_address": "Agoho, Mambajao",
            },
        )
        self.assertEqual(resp2.status_code, 201)
        self.assertEqual(resp2.get_json()["booking"]["customer_phone"], "09990001122")

    def test_customer_history_and_active_booking_endpoints(self):
        # Test creating booking then fetching history and active booking by phone
        with self.app.app_context():
            conn = self.app.get_db() if hasattr(self.app, 'get_db') else None
        
        # Post booking via test client
        resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Test History User",
                "customer_phone": "09187654321",
                "service_type": "pahatud",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Sunken Cemetery",
                "fare_amount": 120.0,
            },
        )
        self.assertEqual(resp.status_code, 201)
        code = resp.get_json()["booking"]["booking_code"]

        # Fetch history via exact phone
        h_resp = self.client.get("/api/customer/history/09187654321")
        self.assertEqual(h_resp.status_code, 200)
        h_data = h_resp.get_json()
        self.assertTrue(h_data["success"])
        self.assertEqual(len(h_data["history"]), 1)
        self.assertEqual(h_data["history"][0]["booking_code"], code)

        # Fetch history with formatted phone (spaces)
        hf_resp = self.client.get("/api/customer/history/0918%20765%204321")
        self.assertEqual(hf_resp.status_code, 200)
        self.assertEqual(len(hf_resp.get_json()["history"]), 1)

        # Fetch active booking via phone query parameter
        act_resp = self.client.get("/api/customer/active-booking?phone=09187654321")
        self.assertEqual(act_resp.status_code, 200)
        act_data = act_resp.get_json()
        self.assertTrue(act_data["active"])
        self.assertEqual(act_data["booking"]["booking_code"], code)

    def test_header_navigation_role_separation(self):
        # 1. On /rider, customer-signin-btn must NOT be present
        r_resp = self.client.get("/rider")
        self.assertEqual(r_resp.status_code, 200)
        r_html = r_resp.get_data(as_text=True)
        self.assertNotIn('id="customer-signin-btn"', r_html)
        self.assertIn("Rider Hub", r_html)

        # 2. On /track/CODE, tracking page renders cleanly
        resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Track Passenger",
                "customer_phone": "09112223344",
                "service_type": "pahatud",
                "pickup_address": "Mambajao Port",
                "dropoff_address": "Agoho",
            },
        )
        self.assertEqual(resp.status_code, 201)
        code = resp.get_json()["booking"]["booking_code"]

        track_resp = self.client.get(f"/track/{code}")
        self.assertEqual(track_resp.status_code, 200)
        t_html = track_resp.get_data(as_text=True)
        self.assertIn(code, t_html)
        self.assertIn("Universal Header Auth Sync", t_html)

    def test_customer_and_rider_registration_and_login_flow(self):
        # 0. Missing or invalid email should fail with 400
        invalid_email_reg = self.client.post(
            "/api/customer/register",
            json={
                "name": "No Email",
                "phone": "0917 111 2233",
                "password": "secretpassword",
                "email": "not-an-email",
            },
        )
        self.assertEqual(invalid_email_reg.status_code, 400)

        # 1. Customer registration with spaced phone
        c_reg = self.client.post(
            "/api/customer/register",
            json={
                "name": "Maria Test",
                "phone": "0917 999 8888",
                "email": "maria.reg@example.com",
                "avatar_base64": "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                "password": "secretpassword",
                "barangay": "Mambajao",
            },
        )
        self.assertEqual(c_reg.status_code, 200)
        c_data = c_reg.get_json()
        self.assertTrue(c_data["success"])
        self.assertEqual(c_data["customer"]["phone"], "09179998888")

        # Customer login with unspaced phone
        c_login = self.client.post(
            "/api/customer/login",
            json={
                "phone": "09179998888",
                "password": "secretpassword",
            },
        )
        self.assertEqual(c_login.status_code, 200)
        self.assertTrue(c_login.get_json()["success"])

        # When customer is logged in, rider nav link is hidden from customer bottom nav
        home_resp = self.client.get("/")
        self.assertEqual(home_resp.status_code, 200)
        home_html = home_resp.get_data(as_text=True)
        self.assertNotIn('id="bottom-nav-rider"', home_html)

        # 2. Rider registration returns pending rider
        r_reg = self.client.post(
            "/api/rider/register",
            json={
                "name": "Rider AutoActive",
                "phone": "0918 555 4444",
                "password": "ridersecret",
                "license_no": "A01-99-888888",
                "bike_model": "Suzuki Raider 150",
                "plate_number": "777-XYZ",
                "municipality": "Mambajao",
            },
        )
        self.assertEqual(r_reg.status_code, 201)
        r_data = r_reg.get_json()
        self.assertTrue(r_data["success"])
        self.assertTrue(r_data["pending"])
        self.assertIn("rider", r_data)
        self.assertEqual(r_data["rider"]["status"], "pending")
        self.assertEqual(r_data["rider"]["phone"], "09185554444")
        new_rider_id = r_data["rider"]["id"]

        # Rider login while pending is blocked
        r_login_pending = self.client.post(
            "/api/rider/login",
            json={
                "phone": "09185554444",
                "password": "ridersecret",
            },
        )
        self.assertEqual(r_login_pending.status_code, 403)
        self.assertTrue(r_login_pending.get_json().get("pending"))

        # Admin approves in-person application
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        appr = self.client.post(f"/api/admin/riders/{new_rider_id}/status", json={"status": "active"})
        self.assertEqual(appr.status_code, 200)

        # Rider login now succeeds
        r_login = self.client.post(
            "/api/rider/login",
            json={
                "phone": "09185554444",
                "password": "ridersecret",
            },
        )
        self.assertEqual(r_login.status_code, 200)
        self.assertTrue(r_login.get_json()["success"])
        self.assertEqual(r_login.get_json()["rider"]["status"], "active")

    def test_customer_avatar_display_and_admin_delete_protection(self):
        # 1. Register customer with avatar photo
        sample_b64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
        reg_resp = self.client.post(
            "/api/customer/register",
            json={
                "name": "Maria Clara Santos",
                "phone": "0917 888 7766",
                "email": "maria.clara@gmail.com",
                "password": "mariapassword123",
                "barangay": "Agoho, Mambajao",
                "avatar_base64": sample_b64,
            },
        )
        self.assertEqual(reg_resp.status_code, 200)
        c_data = reg_resp.get_json()["customer"]
        c_id = c_data["id"]
        self.assertTrue(bool(c_data["avatar_url"]))
        self.assertIn("/media/", c_data["avatar_url"])

        # 2. Check customer profile session has avatar
        with self.client.session_transaction() as sess:
            self.assertEqual(sess["customer_phone"], "09178887766")
            self.assertEqual(sess["customer_avatar"], c_data["avatar_url"])

        # 3. Non-admin cannot delete customer or rider (403 forbidden)
        rid = self._create_active_rider(name="Protected Rider", phone="09172223344")
        del_rider_unauth = self.client.post(f"/api/admin/riders/{rid}/delete")
        self.assertEqual(del_rider_unauth.status_code, 403)

        del_cust_unauth = self.client.post(f"/api/admin/customers/{c_id}/delete")
        self.assertEqual(del_cust_unauth.status_code, 403)

        # 4. Admin deletes successfully
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        del_rider_ok = self.client.post(f"/api/admin/riders/{rid}/delete")
        self.assertEqual(del_rider_ok.status_code, 200)

        del_cust_ok = self.client.post(f"/api/admin/customers/{c_id}/delete")
        self.assertEqual(del_cust_ok.status_code, 200)

        # Deleting non-existent returns 404
        del_404 = self.client.post(f"/api/admin/customers/{c_id}/delete")
        self.assertEqual(del_404.status_code, 404)

    def test_forgot_password_and_admin_reset_flow(self):
        # 1. Setup Rider for forgot-password tests
        r_id = self._create_active_rider(name="Rider Forgot Test", phone="09175551234", bike_model="Yamaha Aerox")
        from db import get_connection
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE riders SET plate_number = '789-CCRC', license_no = 'D01-99-123456' WHERE id = ?", (r_id,))
            conn.commit()
        finally:
            conn.close()

        # Rider Forgot Password - Wrong plate/license
        bad_rider_fp = self.client.post(
            "/api/rider/forgot-password",
            json={"phone": "09175551234", "identifier": "WRONGPLATE", "new_password": "newriderpwd123"},
        )
        self.assertEqual(bad_rider_fp.status_code, 400)

        # Rider Forgot Password - Short password
        short_rider_fp = self.client.post(
            "/api/rider/forgot-password",
            json={"phone": "09175551234", "identifier": "789-CCRC", "new_password": "123"},
        )
        self.assertEqual(short_rider_fp.status_code, 400)

        # Rider Forgot Password - Valid with Plate Number
        ok_rider_fp = self.client.post(
            "/api/rider/forgot-password",
            json={"phone": "09175551234", "identifier": "789CCRC", "new_password": "newriderpwd123"},
        )
        self.assertEqual(ok_rider_fp.status_code, 200)
        self.assertTrue(ok_rider_fp.get_json()["success"])

        # Rider can now login with new password
        rider_login_resp = self.client.post(
            "/api/rider/login",
            json={"phone": "09175551234", "password": "newriderpwd123"},
        )
        self.assertEqual(rider_login_resp.status_code, 200)

        # Rider Forgot Password - Valid with Driver's License
        ok_rider_license_fp = self.client.post(
            "/api/rider/forgot-password",
            json={"phone": "09175551234", "identifier": "D01-99-123456", "new_password": "licenseriderpwd456"},
        )
        self.assertEqual(ok_rider_license_fp.status_code, 200)

        # 2. Setup Customer for forgot-password tests
        c_id = self._create_customer(name="Customer Forgot Test", phone="09187778899", password="initialpass123")
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE customers SET email = 'customer.test@gmail.com' WHERE id = ?", (c_id,))
            conn.commit()
        finally:
            conn.close()

        # Customer Forgot Password - Wrong email
        bad_cust_fp = self.client.post(
            "/api/customer/forgot-password",
            json={"phone": "09187778899", "email": "wrongemail@gmail.com", "new_password": "newcustpwd123"},
        )
        self.assertEqual(bad_cust_fp.status_code, 400)

        # Customer Forgot Password - Valid email
        ok_cust_fp = self.client.post(
            "/api/customer/forgot-password",
            json={"phone": "09187778899", "email": "customer.test@gmail.com", "new_password": "newcustpwd123"},
        )
        self.assertEqual(ok_cust_fp.status_code, 200)
        self.assertTrue(ok_cust_fp.get_json()["success"])

        # Customer can now login with new password
        cust_login_resp = self.client.post(
            "/api/customer/login",
            json={"phone": "09187778899", "password": "newcustpwd123"},
        )
        self.assertEqual(cust_login_resp.status_code, 200)

        # 3. Admin Reset Password Endpoints
        # Unauthorized check
        admin_unauth = self.client.post(f"/api/admin/riders/{r_id}/reset-password", json={"new_password": "adminpwd123"})
        self.assertEqual(admin_unauth.status_code, 403)

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        admin_rider_reset = self.client.post(f"/api/admin/riders/{r_id}/reset-password", json={"new_password": "adminridernew123"})
        self.assertEqual(admin_rider_reset.status_code, 200)

        admin_cust_reset = self.client.post(f"/api/admin/customers/{c_id}/reset-password", json={"new_password": "admincustnew123"})
        self.assertEqual(admin_cust_reset.status_code, 200)

        # Both login successfully with admin-reset passwords
        r_after_admin = self.client.post("/api/rider/login", json={"phone": "09175551234", "password": "adminridernew123"})
        self.assertEqual(r_after_admin.status_code, 200)

        c_after_admin = self.client.post("/api/customer/login", json={"phone": "09187778899", "password": "admincustnew123"})
        self.assertEqual(c_after_admin.status_code, 200)

    def test_login_with_phone_or_email_for_customer_and_rider(self):
        from db import get_connection
        # 1. Customer registration with email and phone
        c_reg = self.client.post(
            "/api/customer/register",
            json={
                "name": "Liza Soberano",
                "phone": "09201234567",
                "email": "liza.soberano@gmail.com",
                "password": "secretcust123",
            },
        )
        self.assertIn(c_reg.status_code, (200, 201))

        # Login using exact phone
        res1 = self.client.post("/api/customer/login", json={"phone": "09201234567", "password": "secretcust123"})
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.get_json()["customer"]["name"], "Liza Soberano")

        # Login using email in the phone field
        res2 = self.client.post("/api/customer/login", json={"phone": "liza.soberano@gmail.com", "password": "secretcust123"})
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()["customer"]["phone"], "09201234567")

        # Login using case-insensitive email
        res3 = self.client.post("/api/customer/login", json={"phone": "LIZA.SOBERANO@GMAIL.COM", "password": "secretcust123"})
        self.assertEqual(res3.status_code, 200)

        # Login using formatted phone (+63 920 123 4567)
        res4 = self.client.post("/api/customer/login", json={"phone": "+63 920 123 4567", "password": "secretcust123"})
        self.assertEqual(res4.status_code, 200)

        # Customer history lookup via email
        res_hist = self.client.get("/api/customer/history/liza.soberano@gmail.com")
        self.assertEqual(res_hist.status_code, 200)
        self.assertEqual(res_hist.get_json()["customer"]["phone"], "09201234567")

        # 2. Rider registration with email and phone
        r_reg = self.client.post(
            "/api/rider/register",
            json={
                "name": "Pedro Penduko",
                "phone": "09281234567",
                "email": "pedro.rider@gmail.com",
                "password": "ridersecret123",
                "bike_model": "Honda Click 125",
                "plate_number": "MC-9988",
                "license_no": "P02-88-123456",
                "municipality": "Mambajao",
                "avatar_base64": "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
            },
        )
        self.assertIn(r_reg.status_code, (200, 201))
        r_id = r_reg.get_json()["rider"]["id"]

        # Approve rider via DB so login succeeds
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE riders SET status = 'active' WHERE id = ?", (r_id,))
            conn.commit()
        finally:
            conn.close()

        # Login rider with phone
        r_login_phone = self.client.post("/api/rider/login", json={"phone": "09281234567", "password": "ridersecret123"})
        self.assertEqual(r_login_phone.status_code, 200)
        self.assertEqual(r_login_phone.get_json()["rider"]["name"], "Pedro Penduko")

        # Login rider with email in phone field
        r_login_email = self.client.post("/api/rider/login", json={"phone": "pedro.rider@gmail.com", "password": "ridersecret123"})
        self.assertEqual(r_login_email.status_code, 200)
        self.assertEqual(r_login_email.get_json()["rider"]["id"], r_id)

        # Login rider with case-insensitive email
        r_login_email_upper = self.client.post("/api/rider/login", json={"phone": "PEDRO.RIDER@GMAIL.COM", "password": "ridersecret123"})
        self.assertEqual(r_login_email_upper.status_code, 200)

        # Login rider with plate number
        r_login_plate = self.client.post("/api/rider/login", json={"phone": "MC-9988", "password": "ridersecret123"})
        self.assertEqual(r_login_plate.status_code, 200)

    def test_rider_portal_contains_active_job_map(self):
        resp = self.client.get("/rider")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("rider-job-map-container", html)
        self.assertIn("rider-job-map", html)
        self.assertIn("data-rider-job-layer", html)
        self.assertIn("rider-job-recenter-btn", html)
        self.assertIn("rider-job-fullscreen-btn", html)

    # ------------------------------------------------------------------
    # Security regression tests
    # ------------------------------------------------------------------
    def test_admin_settings_requires_login_and_hides_hash(self):
        anon = self.client.post("/api/admin/settings", json={"hotline": "0000"})
        self.assertEqual(anon.status_code, 401)
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        ok = self.client.post("/api/admin/settings", json={"hotline": "0917 555 0100"})
        self.assertEqual(ok.status_code, 200)
        self.assertNotIn("admin_password_hash", ok.get_json()["settings"])
        self.assertNotIn("_session_secret", ok.get_json()["settings"])

    def test_admin_session_expires(self):
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time() - 13 * 3600
        self.assertEqual(self.client.post("/api/admin/settings", json={"hotline": "1"}).status_code, 401)

    def test_default_admin_passwords_are_rejected_in_production_mode(self):
        prod_app = create_app({"TESTING": False, "DB_PATH": self.db_path})
        client = prod_app.test_client()
        for weak in ("admin1234", "admin"):
            res = client.post("/api/admin/login", json={"password": weak})
            self.assertEqual(res.status_code, 401)

    def test_admin_password_from_environment(self):
        os.environ["ADMIN_PASSWORD"] = "My-Very-Strong-Pass-77"
        try:
            prod_app = create_app({"TESTING": False, "DB_PATH": self.db_path})
        finally:
            os.environ.pop("ADMIN_PASSWORD", None)
        client = prod_app.test_client()
        self.assertEqual(client.post("/api/admin/login", json={"password": "admin1234"}).status_code, 401)
        self.assertEqual(client.post("/api/admin/login", json={"password": "My-Very-Strong-Pass-77"}).status_code, 200)

    def test_cross_site_post_is_blocked_in_production_mode(self):
        prod_app = create_app({"TESTING": False, "DB_PATH": self.db_path})
        client = prod_app.test_client()
        res = client.post("/api/customer/login", json={"phone": "x", "password": "y"},
                          headers={"Origin": "https://evil.example"})
        self.assertEqual(res.status_code, 403)

    def test_login_is_rate_limited(self):
        app = create_app({"TESTING": True, "DB_PATH": self.db_path, "RATE_LIMIT_IN_TESTS": True})
        client = app.test_client()
        codes = [client.post("/api/customer/login", json={"phone": "09170000001", "password": "wrong-%d" % i}).status_code
                 for i in range(12)]
        self.assertIn(429, codes)

    def test_customer_history_only_for_own_account(self):
        self._create_customer(name="Maria", phone="09183334455", password="custpassword123")
        self.assertEqual(self.client.get("/api/customer/history/09183334455").status_code, 403)
        login = self.client.post("/api/customer/login", json={"phone": "09183334455", "password": "custpassword123"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/api/customer/history/09183334455").status_code, 200)
        self.assertEqual(self.client.get("/api/customer/history/09999999999").status_code, 403)
        me = self.client.get("/api/customer/me").get_json()
        self.assertNotIn("password_hash", me["customer"])

    def test_rider_endpoints_ignore_rider_id_in_request(self):
        r_id = self._create_active_rider(name="Rider A", phone="09170000011")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550199",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        self._as_no_rider()
        spoof = self.client.post(f"/api/bookings/{bk['id']}/accept", json={"rider_id": r_id})
        self.assertEqual(spoof.status_code, 401)
        self.assertEqual(self.client.get("/api/rider/available-jobs").status_code, 401)
        self.assertEqual(self.client.get(f"/api/rider/transactions?rider_id={r_id}").status_code, 400)
        self.assertEqual(self.client.post("/api/rider/location", json={"rider_id": r_id, "lat": 9.2, "lng": 124.7}).status_code, 400)

    def test_upload_rejects_non_images(self):
        r_id = self._create_active_rider(name="Rider B", phone="09170000012")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550198",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        import base64 as b64
        evil = "data:image/jpeg;base64," + b64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>").decode()
        res = self.client.post(f"/api/bookings/{bk['id']}/receipt", json={"receipt_image": evil})
        self.assertEqual(res.status_code, 400)

    def test_receipt_upload_requires_booking_participant(self):
        self._create_active_rider(name="Rider C", phone="09170000013")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550197",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        stranger = self.app.test_client()
        jpeg = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
        self.assertEqual(stranger.post(f"/api/bookings/{bk['id']}/receipt", json={"receipt_image": jpeg}).status_code, 403)
        self.assertEqual(stranger.post(f"/api/bookings/{bk['id']}/status", json={"status": "cancelled"}).status_code, 403)
        self.assertEqual(stranger.get(f"/api/chat/{bk['id']}/messages").status_code, 403)

    def test_chat_sender_role_cannot_be_spoofed(self):
        self._create_active_rider(name="Rider D", phone="09170000014")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550196",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        res = self.client.post(f"/api/chat/{bk['booking_code']}/messages",
                               json={"message": "hello", "sender_role": "rider"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["message"]["sender_role"], "customer")

    def test_media_is_served_as_sandboxed_image_only(self):
        from db import get_connection, save_uploaded_media
        conn = get_connection(self.db_path)
        try:
            save_uploaded_media(conn, "evil.svg", b"<svg onload=alert(1)/>", "image/svg+xml")
            conn.commit()
        finally:
            conn.close()
        res = self.client.get("/media/evil.svg")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, "application/octet-stream")
        self.assertIn("sandbox", res.headers.get("Content-Security-Policy", ""))

    def test_rider_enters_purchase_amount_and_customer_sees_total(self):
        r_id = self._create_active_rider(name="Rider P", phone="09170000021")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550301",
            "pickup_address": "Jollibee Camiguin, Mambajao", "dropoff_address": "Benoni, Mahinog",
            "service_type": "pabili", "item_notes": "1 lechon manok", "estimated_budget": 300}).get_json()["booking"]
        code = bk["booking_code"]

        # not logged in as the assigned rider -> refused
        self._as_no_rider()
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": 275}).status_code, 403)

        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        for bad in (-5, "abc", 10**7, None):
            self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": bad}).status_code, 400)
        ok = self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": 275})
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertEqual(body["purchase_amount"], 275.0)
        self.assertAlmostEqual(body["total_due"], body["fare_amount"] + 275.0, places=2)

        # customer sees it live (tracking API + page) and in the chat
        self._as_no_rider()
        tr = self.client.get(f"/api/bookings/track/{code}").get_json()
        self.assertEqual(tr["booking"]["purchase_amount"], 275.0)
        page = self.client.get(f"/track/{code}").get_data(as_text=True)
        self.assertIn("Total Amount Due", page)
        msgs = self.client.get(f"/api/chat/{code}/messages").get_json()["messages"]
        self.assertTrue(any("275" in m["message"] for m in msgs))

    def test_passenger_ride_has_no_purchase_amount(self):
        r_id = self._create_active_rider(name="Rider Q", phone="09170000022")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550302",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        self._as_rider(r_id)
        self.client.post(f"/api/bookings/{bk['id']}/accept")
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": 100}).status_code, 400)

    def test_baylao_places_resolve_on_the_highway(self):
        for text, lat, lng in (
            ("Baylao Elementary School", 9.24956, 124.69541),
            ("baylao basketball court", 9.24951, 124.69505),
            ("Bahay Pamahalaan ng Barangay Baylao", 9.24951, 124.69505),
        ):
            res = self.client.post("/api/fare-estimate", json={
                "pickup_address": text, "dropoff_address": "Jollibee", "service_type": "pahatud"})
            self.assertEqual(res.status_code, 200)
            pickup = res.get_json()["resolved_pickup"]
            self.assertAlmostEqual(pickup["lat"], lat, places=5)
            self.assertAlmostEqual(pickup["lng"], lng, places=5)

    def test_customer_receipt_shows_rider_name_plate_and_purchase_total(self):
        r_id = self._create_active_rider(name="Rider Receipt", phone="09170000031")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550401",
            "pickup_address": "Jollibee Camiguin, Mambajao", "dropoff_address": "Benoni, Mahinog",
            "service_type": "pabili", "item_notes": "1 lechon manok"}).get_json()["booking"]
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": 275}).status_code, 200)
        self._as_no_rider()
        page = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn("Rider Receipt", page)
        self.assertIn("Plate No.", page)
        self.assertIn("Purchased Items (Rider Input)", page)
        self.assertIn('id="modal-total-fare"', page)
        self.assertNotIn("09170000031", page.split('id="receipt-modal"', 1)[1].split("modal-receipt-img-wrap", 1)[0])
    def test_promo_codes_are_disabled_by_default(self):
        res = self.client.post("/api/promo/validate", json={"code": "WELCOME20", "fare_amount": 100.0})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(res.get_json()["success"])
        payload = {
            "customer_name": "Maria Santos", "customer_phone": "09171234568", "service_type": "pahatud",
            "pickup_address": "Baylao, Mambajao", "dropoff_address": "Jollibee Camiguin",
        }
        plain = self.client.post("/api/bookings", json=payload).get_json()["booking"]
        with_code = self.client.post("/api/bookings", json={**payload, "promo_code": "WELCOME20"}).get_json()["booking"]
        self.assertEqual(float(with_code.get("discount_amount") or 0), 0.0)
        self.assertEqual(with_code["fare_amount"], plain["fare_amount"])
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('id="promo-code-input"', html)

    def test_rider_sees_customer_photo_in_feed_and_active_job(self):
        jpeg = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
        reg = self.client.post("/api/customer/register", json={
            "name": "Angeline Dangan", "phone": "09175550148", "email": "angeline@example.com",
            "password": "secret123", "barangay": "Poblacion", "avatar_base64": jpeg})
        self.assertEqual(reg.status_code, 200, reg.get_data(as_text=True))
        photo = reg.get_json()["customer"]["avatar_url"]
        self.assertTrue(photo.startswith("/media/"))

        r_id = self._create_active_rider(name="Rider Photo", phone="09170000041")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Angeline Dangan", "customer_phone": "09175550148",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]

        self._as_rider(r_id)
        feed = self.client.get("/api/rider/available-jobs").get_json()
        job = next(j for j in feed["jobs"] if j["id"] == bk["id"])
        self.assertEqual(job.get("customer_avatar"), photo)

        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        active = self.client.get("/api/rider/active-job").get_json()
        self.assertEqual(active["job"]["customer_avatar"], photo)
        self.assertEqual(self.client.get(photo).status_code, 200)

        js = self.client.get("/static/js/rider.js").get_data(as_text=True)
        self.assertIn("active-job-customer-avatar", js)
        html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="active-job-customer-avatar"', html)

    def test_island_tour_banner_is_at_the_bottom_of_the_home_page(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertEqual(html.count("Planning an Island Tour"), 1)
        self.assertLess(html.index('id="fare-display"'), html.index("Planning an Island Tour"))
        self.assertLess(html.index("Camiguin Live Island Map"), html.index("Planning an Island Tour"))
        self.assertIn('href="/tours"', html)

    def test_logged_in_customer_gets_compact_passenger_info(self):
        html = self.client.get("/").get_data(as_text=True)
        # compact summary exists, hidden by default, and the real inputs are still in the form
        self.assertIn('id="customer-compact-card" class="hidden"', html)
        self.assertIn('id="customer-name"', html)
        self.assertIn('id="customer-phone"', html)
        js = self.client.get("/static/js/app.js").get_data(as_text=True)
        self.assertIn("customer-compact-card", js)
        self.assertIn("customer-compact-edit", js)

    def test_rider_hub_has_cart_button_that_opens_the_request_list(self):
        from html.parser import HTMLParser

        html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="requests-fab"', html)
        self.assertIn('id="requests-fab-count"', html)
        self.assertIn('id="requests-drawer-close"', html)

        void = {"br", "img", "input", "meta", "link", "hr", "source", "area", "base", "col", "embed", "param", "track", "wbr"}

        class Nesting(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack, self.inside = [], {}

            def handle_starttag(self, tag, attrs):
                if tag in void:
                    return
                attrs = dict(attrs)
                el_id = attrs.get("id")
                self.stack.append(el_id or "")
                if el_id:
                    self.inside[el_id] = "requests-drawer" in self.stack[:-1]

            def handle_endtag(self, tag):
                if tag in void:
                    return
                if self.stack:
                    self.stack.pop()

        parser = Nesting()
        parser.feed(html)
        # only the booking requests live inside the full-screen drawer ...
        self.assertTrue(parser.inside["available-jobs-feed"])
        self.assertTrue(parser.inside["jobs-count-pill"])
        # ... earnings, advisory, reserved trips and the active trip must NOT be swallowed by it
        for el_id in ("rider-today-earnings", "open-rider-txns-btn", "rider-club-advisory-banner",
                      "rider-scheduled-card", "rider-active-job-box", "requests-fab"):
            self.assertIn(el_id, parser.inside, el_id)
            self.assertFalse(parser.inside[el_id], f"{el_id} is wrongly inside the requests drawer")
        self.assertLess(html.index('id="rider-active-job-box"'), html.index('id="requests-drawer"'))
        # earnings are shown at the top of the dashboard, right after the online/offline banner
        self.assertLess(html.index('rider-status-banner'), html.index('id="rider-today-earnings"'))
        self.assertLess(html.index('id="rider-today-earnings"'), html.index('id="rider-active-job-box"'))

    def test_reviews_api_returns_total_average_and_supports_limit(self):
        from db import get_connection, create_review

        r_id = self._create_active_rider(name="Rider Many Reviews", phone="09170000051")
        conn = get_connection(self.db_path)
        try:
            for i in range(12):
                create_review(conn, None, r_id, f"Pax {i}", 5 if i % 2 == 0 else 4, f"comment {i}")
            conn.commit()
        finally:
            conn.close()

        default = self.client.get(f"/api/reviews/{r_id}").get_json()
        self.assertEqual(len(default["reviews"]), 10)          # old behaviour kept for other callers
        self.assertEqual(default["total"], 12)
        self.assertAlmostEqual(default["average"], 4.5, places=2)

        more = self.client.get(f"/api/reviews/{r_id}?limit=100").get_json()
        self.assertEqual(len(more["reviews"]), 12)
        self.assertEqual(more["reviews"][0]["customer_name"], "Pax 11")   # newest first

        js = self.client.get("/static/js/rider.js").get_data(as_text=True)
        self.assertIn("rider-reviews-toggle", js)
        self.assertIn("REVIEWS_PREVIEW_COUNT", js)
        self.assertIn('id="rider-reviews-toggle"', self.client.get("/rider").get_data(as_text=True))

    def test_home_history_card_shows_summary_only(self):
        html = self.client.get("/").get_data(as_text=True)
        # summary + "View Full History" stay; the list of recent trips moves to the history page only
        self.assertIn('id="customer-home-history-card"', html)
        self.assertIn('id="customer-home-trips-count"', html)
        self.assertIn('href="/history"', html)
        self.assertNotIn('id="customer-home-recent-feed"', html)

    def test_receipt_modals_are_scrollable_and_closable(self):
        css = self.client.get("/static/css/style.css").get_data(as_text=True)
        self.assertIn(".modal-backdrop .modal-card", css)
        self.assertIn("overflow-y: auto", css.split(".modal-backdrop .modal-card", 1)[1][:400])
        self.assertIn("position: sticky", css.split(".modal-card > .modal-header", 1)[1][:200])

        rider_html = self.client.get("/rider").get_data(as_text=True)
        modal = rider_html.split('id="rider-receipt-modal"', 1)[1].split("rider-transactions-modal", 1)[0]
        self.assertIn("close-rider-receipt-btn", modal)
        self.assertIn("✕ Close", modal)          # extra close button at the bottom of the receipt

        r_id = self._create_active_rider(name="Rider Modal", phone="09170000061")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax", "customer_phone": "09175550501",
            "pickup_address": "Balbagon Port", "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud"}).get_json()["booking"]
        page = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        cmodal = page.split('id="receipt-modal"', 1)[1]
        self.assertIn("close-receipt-btn", cmodal)
        self.assertIn("✕ Close", cmodal)

    def test_health_endpoints(self):
        for path in ("/api/health", "/health", "/healthz"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
            data = resp.get_json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["backend"], "sqlite")
            self.assertRegex(data["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            self.assertNotIn("Set-Cookie", resp.headers)

            head_resp = self.client.head(path)
            self.assertEqual(head_resp.status_code, 200, f"HEAD {path}")
            self.assertNotIn("Set-Cookie", head_resp.headers)

        db_resp = self.client.get("/api/health?db=1")
        self.assertEqual(db_resp.status_code, 200)
        self.assertEqual(db_resp.get_json()["status"], "ok")
        self.assertEqual(db_resp.get_json()["backend"], "sqlite")

    def test_admin_recent_bookings_period_filter(self):
        self._create_active_rider(name="Rider Filter Test", phone="09170000077")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Pax Filter",
            "customer_phone": "09175550777",
            "pickup_address": "Balbagon Port",
            "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud",
        }).get_json()["booking"]

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        bookings_pane = html.split('id="pane-bookings"', 1)[1].split('id="pane-ledger"', 1)[0]
        for period, label in (("all", "All-Time"), ("today", "Today"), ("weekly", "Weekly"), ("monthly", "Monthly")):
            self.assertIn(f'data-period="{period}"', bookings_pane)
            self.assertIn(f"filterBookingsByPeriod('{period}')", bookings_pane)
            self.assertIn(label, bookings_pane)

        created_date = str(bk["created_at"])[:10]
        self.assertIn(f'class="booking-row" data-created-date="{created_date}"', bookings_pane)
        self.assertIn(f'class="mobile-record-card booking-card" data-created-date="{created_date}"', bookings_pane)
        self.assertIn('id="bookings-filter-empty-desktop"', bookings_pane)
        self.assertIn('id="bookings-filter-empty-mobile"', bookings_pane)
        self.assertIn("window.filterBookingsByPeriod = function", html)

    def test_admin_tariff_changes_propagate_to_calculation_ui_and_survive_restart(self):
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        # Save custom rates including 50.0 / 15.0 (previously overwritten on restart) and distinct Pabili vs Pasugo fees
        save_resp = self.client.post(
            "/api/admin/settings",
            json={
                "base_fare": "50.0",
                "base_km": "2.0",
                "per_km_rate": "15.0",
                "min_fare": "50.0",
                "pabili_service_fee": "35",
                "pasugo_service_fee": "25",
                "queuing_fee": "40",
                "hinterland_fee": "45",
            },
        )
        self.assertEqual(save_resp.status_code, 200)
        self.assertTrue(save_resp.get_json()["success"])

        # 1. Verify /api/fare-estimate uses new base/per-km and SEPARATE pasugo vs pabili fees
        est_ride = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pahatud",
            },
        ).get_json()
        # 4 km = 50 + (4-2)*15 = 80
        self.assertEqual(est_ride["fare_amount"], 80.0)

        est_pasugo = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pasugo",
            },
        ).get_json()
        # 80 + 25 pasugo fee = 105
        self.assertEqual(est_pasugo["fare_amount"], 105.0)
        self.assertEqual(est_pasugo["breakdown"]["service_fee"], 25.0)

        est_pabili = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pabili",
                "is_large_store": True, "is_hinterland": True,
            },
        ).get_json()
        # 80 + 35 pabili + 40 queuing + 45 hinterland = 200
        self.assertEqual(est_pabili["fare_amount"], 200.0)
        self.assertEqual(est_pabili["breakdown"]["service_fee"], 35.0)
        self.assertEqual(est_pabili["breakdown"]["queuing_fee"], 40.0)
        self.assertEqual(est_pabili["breakdown"]["hinterland_fee"], 45.0)

        # 2. Verify booking uses live hinterland fee in note tag as well
        bk_resp = self.client.post(
            "/api/bookings",
            json={
                "customer_name": "Tariff Tester",
                "customer_phone": "09175550888",
                "pickup_address": "Mambajao Public Market",
                "dropoff_address": "Ardent Hot Spring",
                "road_km": 4.0,
                "service_type": "pasugo",
            },
        ).get_json()
        self.assertEqual(bk_resp["booking"]["fare_amount"], 150.0)  # 80 + 25 pasugo + 45 hinterland
        self.assertIn("[🏔️ Hinterland / Bukid Route +₱45]", bk_resp["booking"]["item_notes"])

        # 3. Verify customer home page labels, matrix, and CCRC_TARIFF update automatically
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Delivery (+₱25)", home_html)
        self.assertIn("Shopping (+₱35)", home_html)
        self.assertIn("Large Supermarket Queuing (+₱40)", home_html)
        self.assertIn("Hinterland / Mountain Route (+₱45)", home_html)
        self.assertIn("1-2 km = ₱50 base, ₱15 per succeeding road km", home_html)
        self.assertIn("<tr><td>1 KM</td><td><strong>₱50</strong></td></tr>", home_html)
        self.assertIn("<tr><td>4 KMS</td><td><strong>₱80</strong></td></tr>", home_html)
        self.assertIn("window.CCRC_TARIFF =", home_html)

        # 4. Verify zero surcharge works (does not fall back to default 20)
        f_zero, _, bd_zero = calculate_fare(2.0, "pasugo", {
            "base_fare": "50", "base_km": "2", "per_km_rate": "15", "min_fare": "50",
            "pasugo_service_fee": "0", "pabili_service_fee": "35",
        })
        self.assertEqual(bd_zero["service_fee"], 0.0)
        self.assertEqual(f_zero, 50.0)

        # 5. Verify 50.0 / 15.0 settings survive a fresh server restart (init_db / _seed_initial_data)
        restarted_app = create_app({"TESTING": True, "DB_PATH": self.db_path})
        restarted_client = restarted_app.test_client()
        est_after = restarted_client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pahatud",
            },
        ).get_json()
        self.assertEqual(est_after["fare_amount"], 80.0)

    def test_admin_reset_launch_data_safety_and_selective_clearing(self):
        from db import get_connection, save_uploaded_media, create_review, add_booking_message

        # 1. Seed rider (with avatar), customer, custom tariff, booking (with receipt + chat + review)
        r_id = self._create_active_rider(name="Real Club Rider", phone="09170000091")
        c_id = self._create_customer(name="Test Customer Launch", phone="09180000092")

        conn = get_connection(self.db_path)
        try:
            rider_avatar = save_uploaded_media(conn, "rider_keep.png", b"\x89PNG\r\n\x1a\nkept", "image/png")
            receipt_img = save_uploaded_media(conn, "receipt_old.png", b"\x89PNG\r\n\x1a\nold", "image/png")
            conn.execute("UPDATE riders SET avatar_url = ?, total_trips = 7, rating_avg = 4.2 WHERE id = ?", (rider_avatar, r_id))
            conn.execute("UPDATE customers SET total_rides = 3, total_spent = 250.0 WHERE id = ?", (c_id,))
            conn.commit()
        finally:
            conn.close()

        bk = self.client.post("/api/bookings", json={
            "customer_name": "Test Customer Launch",
            "customer_phone": "09180000092",
            "pickup_address": "Balbagon Port",
            "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud",
        }).get_json()["booking"]

        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE bookings SET receipt_url = ? WHERE id = ?", (receipt_img, bk["id"]))
            add_booking_message(conn, bk["id"], "customer", "Test Customer Launch", "Test chat message")
            create_review(conn, bk["id"], r_id, "Test Customer Launch", 5, "Great test ride")
            conn.commit()
        finally:
            conn.close()

        # Unauthenticated request must fail (401)
        unauth = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "RESET", "admin_password": "admin1234", "wipe_bookings": True
        })
        self.assertEqual(unauth.status_code, 401)

        # Authenticate as admin and customize tariff
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        self.client.post("/api/admin/settings", json={"base_fare": "45", "per_km_rate": "20"})

        # Missing RESET confirmation -> 400
        bad_confirm = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "reset", "admin_password": "admin1234", "wipe_bookings": True
        })
        self.assertEqual(bad_confirm.status_code, 400)

        # Wrong admin password -> 403
        bad_pwd = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "RESET", "admin_password": "wrongpassword", "wipe_bookings": True
        })
        self.assertEqual(bad_pwd.status_code, 403)

        # No checkboxes selected -> 400
        none_sel = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "RESET", "admin_password": "admin1234",
            "wipe_bookings": False, "wipe_customers": False, "wipe_riders": False,
        })
        self.assertEqual(none_sel.status_code, 400)

        # 2. Selective reset: clear bookings/txns/chat/reviews only, KEEP riders + customers + settings
        res1 = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "RESET",
            "admin_password": "admin1234",
            "wipe_bookings": True,
            "wipe_customers": False,
            "wipe_riders": False,
        })
        self.assertEqual(res1.status_code, 200)
        body1 = res1.get_json()
        self.assertTrue(body1["success"])
        self.assertEqual(body1["cleared"]["bookings"], 1)
        self.assertEqual(body1["cleared"]["reviews"], 1)
        self.assertEqual(body1["cleared"]["booking_messages"], 1)
        self.assertEqual(body1["cleared"]["riders"], 0)
        self.assertEqual(body1["cleared"]["customers"], 0)

        conn = get_connection(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM bookings").fetchone()["c"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM booking_messages").fetchone()["c"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM reviews").fetchone()["c"], 0)
            # Rider & customer kept with reset stats
            rider_row = conn.execute("SELECT * FROM riders WHERE id = ?", (r_id,)).fetchone()
            self.assertIsNotNone(rider_row)
            self.assertEqual(rider_row["total_trips"], 0)
            self.assertEqual(rider_row["rating_avg"], 5.0)
            cust_row = conn.execute("SELECT * FROM customers WHERE id = ?", (c_id,)).fetchone()
            self.assertIsNotNone(cust_row)
            self.assertEqual(cust_row["total_rides"], 0)
            self.assertEqual(cust_row["total_spent"], 0.0)
            # Kept rider avatar preserved, old receipt media removed
            media_names = {r["filename"] for r in conn.execute("SELECT filename FROM uploaded_media").fetchall()}
            self.assertIn("rider_keep.png", media_names)
            self.assertNotIn("receipt_old.png", media_names)
            # Tariff settings preserved
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key = 'base_fare'").fetchone()["value"], "45")
        finally:
            conn.close()

        # 3. Full reset: clear riders & customers too, settings still preserved
        res2 = self.client.post("/api/admin/reset-launch-data", json={
            "confirm_text": "RESET",
            "admin_password": "admin1234",
            "wipe_bookings": True,
            "wipe_customers": True,
            "wipe_riders": True,
        })
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()["cleared"]["riders"], 1)
        self.assertEqual(res2.get_json()["cleared"]["customers"], 1)

        conn = get_connection(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM riders").fetchone()["c"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM uploaded_media").fetchone()["c"], 0)
            # Settings & admin password hash still intact
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key = 'base_fare'").fetchone()["value"], "45")
            self.assertTrue(conn.execute("SELECT value FROM settings WHERE key = 'admin_password_hash'").fetchone()["value"])
        finally:
            conn.close()

        # Admin page renders the Clear Test Data panel cleanly
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-reset-launch-form"', admin_html)
        self.assertIn("/api/admin/reset-launch-data", admin_html)

    def test_admin_backup_destination_chooser_device_or_cloud(self):
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('id="admin-backup-action-btn"', html)
        self.assertIn('id="admin-backup-share-btn"', html)
        self.assertIn('id="gdrive-webhook-upload-btn"', html)
        self.assertIn('id="set-gdrive-webhook"', html)
        self.assertIn("window.runAdminBackup = async function", html)
        self.assertIn("window.saveGdriveWebhook = async function", html)
        # Ensure window.showSaveFilePicker is invoked BEFORE fetch("/api/admin/backup") so browser keeps user gesture
        run_fn = html.split("window.runAdminBackup = async function", 1)[1].split("window.backupToGoogleDrive", 1)[0]
        picker_idx = run_fn.find("window.showSaveFilePicker(")
        fetch_idx = run_fn.find('fetch("/api/admin/backup"')
        self.assertGreater(picker_idx, 0)
        self.assertGreater(fetch_idx, picker_idx)
        # Ensure Taripa form stays clean with NO duplicate backup section inside it
        taripa_form = html.split('id="admin-settings-form"', 1)[1].split("</form>", 1)[0]
        self.assertNotIn("set-gdrive-webhook", taripa_form)
        # Ensure /api/admin/backup endpoint still downloads valid JSON
        bkp = self.client.get("/api/admin/backup")
        self.assertEqual(bkp.status_code, 200)
        self.assertIn("attachment; filename=", bkp.headers.get("Content-Disposition", ""))
        self.assertIn("tables", bkp.get_json())

    def test_advisory_broadcast_to_riders_html_order_and_expired_guard(self):
        from html.parser import HTMLParser
        from db import get_connection, update_settings

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        # 1. Broadcasting with an already-expired timestamp must be rejected (HTTP 400)
        expired_res = self.client.post("/api/admin/advisory", json={
            "category": "night_fare",
            "title": "Night Notice",
            "message": "Turn on headlights",
            "expires_at": "2020-01-01T10:00",
            "show_customers": False,
            "show_riders": True,
        })
        self.assertEqual(expired_res.status_code, 400)
        self.assertIn("expired", expired_res.get_json()["error"].lower())

        # 2. If DB already holds an old expired advisory, Admin form must NOT prefill stale expires_at
        conn = get_connection(self.db_path)
        try:
            update_settings(conn, {
                "advisory_enabled": "1",
                "advisory_message": "Old notice",
                "advisory_expires_at": "2020-01-01T10:00",
                "advisory_show_riders": "1",
            })
            conn.commit()
        finally:
            conn.close()
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="adv-expires-at" name="expires_at" value=""', admin_html)

        # 3. Valid broadcast to riders shows live on /api/advisory and on /rider HTML
        ok_res = self.client.post("/api/admin/advisory", json={
            "category": "night_fare",
            "title": "Night Dispatch Notice",
            "message": "Headlights on please",
            "expires_at": "",
            "show_customers": False,
            "show_riders": True,
        })
        self.assertEqual(ok_res.status_code, 200)
        adv = ok_res.get_json()["advisory"]
        self.assertTrue(adv["show_riders"])
        self.assertFalse(adv["is_expired"])

        rider_html = self.client.get("/rider").get_data(as_text=True)
        # Advisory banner DOM element must come BEFORE its script so getElementById never returns null
        banner_pos = rider_html.index('id="rider-club-advisory-banner"')
        script_pos = rider_html.index('window.dismissRiderCcrcAdvisory = function()')
        self.assertLess(banner_pos, script_pos)
        self.assertIn("Night Dispatch Notice", rider_html)
        self.assertIn("Headlights on please", rider_html)

        # Verify #rider-scheduled-card is NOT nested inside #rider-club-advisory-banner
        void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

        class BannerNesting(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.scheduled_inside_banner = None

            def handle_starttag(self, tag, attrs):
                if tag in void:
                    return
                id_val = dict(attrs).get("id")
                if id_val == "rider-scheduled-card":
                    self.scheduled_inside_banner = "rider-club-advisory-banner" in self.stack
                self.stack.append(id_val or tag)

            def handle_endtag(self, tag):
                if tag in void:
                    return
                if self.stack:
                    self.stack.pop()

        p = BannerNesting()
        p.feed(rider_html)
        self.assertIs(p.scheduled_inside_banner, False)

    def test_share_app_qr_button_and_modal_on_customer_rider_and_admin(self):
        # 1. Customer Home Dashboard
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="open-customer-qr-btn"', home_html)
        self.assertIn('id="ccrc-share-qr-modal"', home_html)
        self.assertIn("window.openCcrcQrModal('main', false)", home_html)

        # 2. Rider Dashboard
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="open-rider-qr-btn"', rider_html)
        self.assertIn('id="ccrc-share-qr-modal"', rider_html)
        self.assertIn("window.openCcrcQrModal('main', true)", rider_html)

        # 3. Authenticated Admin Dashboard
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="open-admin-qr-btn"', admin_html)
        self.assertIn('id="ccrc-share-qr-modal"', admin_html)
        self.assertIn("window.openCcrcQrModal('main', true)", admin_html)

    def test_tour_guide_fixed_day_package_end_to_end(self):
        from db import calculate_fare

        # 1. Pure fare calculation: tour_guide ignores distance and all metered surcharges
        fare, km, bd = calculate_fare(
            km=25.0,
            service_type="tour_guide",
            settings={"tour_guide_day_rate": "1500", "hinterland_fee": "30", "queuing_fee": "30"},
            is_large_store=True,
            extra_stores_count=2,
            is_bulky_or_high_value=True,
            is_hinterland=True,
        )
        self.assertEqual(fare, 1500.0)
        self.assertEqual(km, 0.0)
        self.assertTrue(bd.get("fixed_package"))
        self.assertEqual(bd.get("hinterland_fee"), 0.0)

        # 2. /api/fare-estimate short-circuits to fixed package without needing dropoff
        est = self.client.post(
            "/api/fare-estimate",
            json={"service_type": "tour_guide", "pickup_address": "Paras Beach Resort, Yumbing"},
        )
        self.assertEqual(est.status_code, 200)
        est_json = est.get_json()
        self.assertEqual(est_json["fare_amount"], 1500.0)
        self.assertEqual(est_json["estimated_km"], 0)
        self.assertTrue(est_json["fixed_package"])

        # 3. Home page and /tours page render fixed 1-Day Tour Guide Package cards (regression check for empty /tours)
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-service="tour_guide"', home_html)
        self.assertIn("₱1,500 / Day Fixed", home_html)
        self.assertIn('id="tour-guide-package-banner"', home_html)

        tours_html = self.client.get("/tours").get_data(as_text=True)
        self.assertEqual(self.client.get("/tours").status_code, 200)
        self.assertIn("1-Day Camiguin Whole Island Tour Guide", tours_html)
        self.assertIn("₱1,500", tours_html)
        self.assertIn("/?service=tour_guide&tour=", tours_html)

        # 4. Creating a 1-Day Tour Guide booking with empty dropoff & upland stops locks ₱1,500 with zero hinterland surcharge
        r_id = self._create_active_rider(name="Tour Guide Marco", phone="09175551500")
        bk_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "tour_guide",
                "customer_name": "Tourist Ana",
                "customer_phone": "09185551500",
                "pickup_address": "Paras Beach Resort, Yumbing",
                "dropoff_address": "",
                "item_notes": "White Island, Ardent Hot Spring, Katibawasan Falls",
                "payment_method": "cash",
            },
        )
        self.assertEqual(bk_resp.status_code, 201)
        bk_data = bk_resp.get_json()
        bk = bk_data["booking"]
        self.assertEqual(bk["service_type"], "tour_guide")
        self.assertEqual(bk["fare_amount"], 1500.0)
        self.assertEqual(bk["estimated_km"], 0.0)
        self.assertEqual(bk["dropoff_address"], "Camiguin 1-Day Island Tour (Multiple Stops)")
        self.assertNotIn("Hinterland", bk["item_notes"])

        # 5. Track page formats 1-Day Tour Guide cleanly (no 0.0 km, no raw tour_guide)
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn("1-Day Tour Guide", track_html)
        self.assertIn("Fixed 1-Day Package", track_html)
        self.assertIn("₱1,500", track_html)

        # 6. Assigned rider cannot attach a Pabili purchase amount to a tour_guide booking
        with self.client.session_transaction() as sess:
            sess["rider_id"] = r_id
        acc = self.client.post(f"/api/bookings/{bk['id']}/accept", json={"rider_id": r_id})
        self.assertEqual(acc.status_code, 200)
        purch = self.client.post(f"/api/bookings/{bk['id']}/purchase", json={"amount": 250})
        self.assertEqual(purch.status_code, 400)

        # 7. Group booking of 2 Tour Guides charges ₱1,500 per Tour Guide (₱3,000 total)
        grp_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "tour_guide",
                "riders_count": 2,
                "customer_name": "Couple Guest",
                "customer_phone": "09185551501",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "",
                "item_notes": "Whole island couple tour",
            },
        )
        self.assertEqual(grp_resp.status_code, 201)
        grp_data = grp_resp.get_json()
        self.assertEqual(len(grp_data["bookings"]), 2)
        self.assertEqual(grp_data["group_summary"]["total_fare"], 3000.0)
        self.assertTrue(all(b["fare_amount"] == 1500.0 for b in grp_data["bookings"]))

        # 8. Admin can dynamically update tour_guide_day_rate and all pages/APIs reflect it immediately
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        upd = self.client.post("/api/admin/settings", json={"tour_guide_day_rate": "1800"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.get_json()["settings"]["tour_guide_day_rate"], "1800")

        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="set-tour-guide-rate"', admin_html)
        self.assertIn('value="1800"', admin_html)
        self.assertIn("1-Day Tour Guide", admin_html)

        with self.client.session_transaction() as sess:
            sess.pop("rider_id", None)
        self.assertIn("₱1,800 / Day Fixed", self.client.get("/").get_data(as_text=True))
        self.assertIn("₱1,800", self.client.get("/tours").get_data(as_text=True))
        pkg_api = self.client.get("/api/tour-packages").get_json()["packages"]
        self.assertTrue(all(p["rate"] == 1800 for p in pkg_api))

    def test_extra_passenger_plus_one_doubles_fare_end_to_end(self):
        from db import calculate_fare

        # 1. Pure fare calculation: 2km base ₱40 -> ₱80; 4km ₱76 -> ₱152; upland 4km ₱106 -> ₱212
        solo_2km, _, bd_solo = calculate_fare(2.0, "pahatud", {}, extra_passenger=False)
        plus1_2km, _, bd_plus1 = calculate_fare(2.0, "pahatud", {}, extra_passenger=True)
        self.assertEqual(solo_2km, 40.0)
        self.assertEqual(plus1_2km, 80.0)
        self.assertTrue(bd_plus1["extra_passenger"])
        self.assertEqual(bd_plus1["fare_multiplier"], 2)
        self.assertEqual(bd_plus1["solo_fare"], 40.0)

        plus1_4km, _, _ = calculate_fare(4.0, "pahatud", {}, extra_passenger=True)
        self.assertEqual(plus1_4km, 152.0)  # (40 + 2*18) * 2

        plus1_upland, _, _ = calculate_fare(4.0, "pahatud", {}, is_hinterland=True, extra_passenger=True)
        self.assertEqual(plus1_upland, 212.0)  # (76 + 30) * 2

        # Non-passenger services MUST NOT double even if extra_passenger=True is passed
        pasugo_fare, _, bd_pasugo = calculate_fare(2.0, "pasugo", {}, extra_passenger=True)
        self.assertEqual(pasugo_fare, 60.0)  # 40 + 20 pasugo, NOT 120
        self.assertFalse(bd_pasugo["extra_passenger"])

        tour_fare, _, bd_tour = calculate_fare(0.0, "tour_guide", {"tour_guide_day_rate": "1500"}, extra_passenger=True)
        self.assertEqual(tour_fare, 1500.0)
        self.assertFalse(bd_tour["extra_passenger"])

        # 2. /api/fare-estimate doubles fare when extra_passenger=True for pahatud
        est_solo = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pahatud", "extra_passenger": False,
            },
        ).get_json()
        est_plus1 = self.client.post(
            "/api/fare-estimate",
            json={
                "pickup_lat": 9.25405, "pickup_lng": 124.71636,
                "dropoff_lat": 9.23802, "dropoff_lng": 124.73950,
                "road_km": 4.0, "service_type": "pahatud", "extra_passenger": True,
            },
        ).get_json()
        self.assertEqual(est_solo["fare_amount"], 76.0)
        self.assertEqual(est_plus1["fare_amount"], 152.0)
        self.assertTrue(est_plus1["extra_passenger"])
        self.assertEqual(est_plus1["passengers_per_rider"], 2)

        # 3. Customer home page exposes the Passenger +1 selector
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="passenger-extra-card"', home_html)
        self.assertIn('id="pax-plus1-radio"', home_html)
        self.assertIn("Passenger +1", home_html)
        self.assertIn("×2 Fare", home_html)

        # 4. Creating a Passenger +1 booking doubles fare & tags item_notes for riders and tracker
        bk_resp = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "extra_passenger": True,
                "passengers_per_rider": 2,
                "customer_name": "Juan & Maria",
                "customer_phone": "09185552200",
                "pickup_address": "Mambajao Public Market",
                "dropoff_address": "Balbagon Port",
                "pickup_lat": 9.25310, "pickup_lng": 124.71660,
                "dropoff_lat": 9.24390, "dropoff_lng": 124.73794,
                "road_km": 4.0,
            },
        )
        self.assertEqual(bk_resp.status_code, 201)
        bk = bk_resp.get_json()["booking"]
        self.assertEqual(bk["fare_amount"], 152.0)
        self.assertIn("[👥 Passenger +1 (2 Passengers · ×2 Fare)]", bk["item_notes"])

        # 5. Track page renders the Passenger +1 (×2 Fare) badge in header & receipt
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn("Passenger +1 (×2 Fare)", track_html)
        self.assertIn("₱152", track_html)

    def test_fullscreen_map_window_controls_present(self):
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="open-big-map-btn"', home_html)
        self.assertIn('id="map-fullscreen-bottombar"', home_html)
        self.assertIn('id="map-fs-confirm-btn"', home_html)
        self.assertIn('id="map-fs-fare-text"', home_html)
        self.assertIn('booking-map-shell', home_html)

        js = self.client.get("/static/js/app.js").get_data(as_text=True)
        self.assertIn("function openMapWindow(", js)
        self.assertIn("function closeMapWindow(", js)
        self.assertIn("syncMapFullscreenSummary()", js)

    def test_how_to_book_modal_reflects_latest_features_and_tariff(self):
        home_html = self.client.get("/").get_data(as_text=True)
        modal_start = home_html.index('id="ccrc-how-to-book-modal"')
        modal_html = home_html[modal_start:]
        self.assertIn("HOW TO BOOK (4 EASY STEPS)", modal_html)
        self.assertIn("Full-Screen Map Window", modal_html)
        self.assertIn("Confirm Pin &amp; Done", modal_html)
        self.assertIn("Passenger +1 (×2 Fare)", modal_html)
        self.assertIn("1-DAY TOUR GUIDE PACKAGE", modal_html)
        self.assertIn("₱1,500 / Day", modal_html)
        self.assertIn("Share App QR", modal_html)
        self.assertIn("ccrc_how_to_book_seen_v2", modal_html)

        # Updating Admin tariff dynamically updates the How to Book CCRC guide modal
        from db import get_connection, update_settings
        conn = get_connection(self.db_path)
        try:
            update_settings(conn, {"tour_guide_day_rate": "1800", "base_fare": "45"})
            conn.commit()
        finally:
            conn.close()
        updated_html = self.client.get("/").get_data(as_text=True)
        updated_modal = updated_html[updated_html.index('id="ccrc-how-to-book-modal"'):]
        self.assertIn("₱1,800 / Day", updated_modal)
        self.assertIn("Base <strong>₱45</strong>", updated_modal)

    def test_road_route_multi_mirror_no_poisoned_fallback_and_valhalla_decoder(self):
        from unittest.mock import patch
        import io
        import json
        import db as ccrc_db

        # 1. Offline fallback must not create fake Z-staircases or backwards V-spikes on short hops
        km_short, coords_short = ccrc_db.compute_island_road_network_route(
            9.24971, 124.71667, 9.25111, 124.71050
        )
        self.assertGreater(km_short, 0.3)
        self.assertEqual(len(coords_short), 2)

        # 2. Valhalla polyline6 decoder produces valid Camiguin [lat, lng] coordinates
        # Encode two Camiguin points via simple check using known Valhalla shape
        decoded = ccrc_db._decode_polyline6("_p~iF~ps|U_ulLnnqC")
        self.assertEqual(len(decoded), 2)

        # 3. Fallback routes must NEVER poison _ROAD_ROUTE_CACHE
        ccrc_db._ROAD_ROUTE_CACHE.clear()
        with patch("urllib.request.urlopen", side_effect=OSError("network down")):
            km_fb, pts_fb, src_fb = ccrc_db.calculate_road_km_with_source(
                9.24971, 124.71667, 9.13904, 124.79420
            )
            self.assertEqual(src_fb, "fallback")
            self.assertGreater(km_fb, 10.0)
            self.assertGreater(len(pts_fb), 2)
            self.assertEqual(len(ccrc_db._ROAD_ROUTE_CACHE), 0)

        # 4. Successful OSRM mirror returns exact road coords, caches them, and /api/road-route exposes metadata
        fake_osrm = json.dumps({
            "code": "Ok",
            "routes": [{
                "distance": 4750.0,
                "geometry": {
                    "coordinates": [
                        [124.71667, 9.24971],
                        [124.71710, 9.24010],
                        [124.71793, 9.21358],
                    ]
                },
            }],
        }).encode("utf-8")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.close()

        with patch("urllib.request.urlopen", return_value=_FakeResp(fake_osrm)):
            resp = self.client.get(
                "/api/road-route?p_lat=9.24971&p_lng=124.71667&d_lat=9.21358&d_lng=124.71793"
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertEqual(payload["road_km"], 4.75)
            self.assertEqual(payload["distance_km"], 4.75)
            self.assertTrue(payload["is_exact_road"])
            self.assertEqual(payload["route_source"], "osrm_de")
            self.assertEqual(payload["route_coords"][0], [9.24971, 124.71667])
            self.assertEqual(len(ccrc_db._ROAD_ROUTE_CACHE), 1)

        # 5. Frontend includes browser-direct OSM fallback & road renderer helpers
        js = self.client.get("/static/js/app.js").get_data(as_text=True)
        self.assertIn("fetchDirectOsmRoadRoute", js)
        self.assertIn("drawRoadPolyline", js)
        self.assertIn("clearRouteLayers", js)

    def test_bagsakan_mambajao_updated_to_mr_diy(self):
        # 1. Searching "bagsakan" resolves directly to Mr. DIY Camiguin (Formerly Bagsakan)
        resp_bag = self.client.get("/api/places/search?q=bagsakan")
        self.assertEqual(resp_bag.status_code, 200)
        places_bag = resp_bag.get_json()["places"]
        self.assertGreater(len(places_bag), 0)
        self.assertIn("Mr. DIY Camiguin", places_bag[0]["name"])
        self.assertAlmostEqual(places_bag[0]["lat"], 9.25389, places=4)
        self.assertAlmostEqual(places_bag[0]["lng"], 124.71620, places=4)

        # 2. Searching "mr diy" also resolves directly to the updated Mr. DIY entry
        resp_diy = self.client.get("/api/places/search?q=mr+diy")
        self.assertEqual(resp_diy.status_code, 200)
        places_diy = resp_diy.get_json()["places"]
        self.assertGreater(len(places_diy), 0)
        self.assertIn("Mr. DIY Camiguin (Formerly Bagsakan)", places_diy[0]["name"])

        # 3. Popular Destinations chip and map POI overlay exist on frontend
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Mr. DIY (Old Bagsakan)", home_html)
        js = self.client.get("/static/js/app.js").get_data(as_text=True)
        self.assertIn("CCRC_MAP_UPDATED_LANDMARKS", js)
        self.assertIn("🛠️ MR. DIY", js)

    def test_customer_page_defaults_to_passenger_service(self):
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('class="service-tab-btn active" data-service="pahatud"', home_html)
        self.assertIn('class="service-tab-btn service-tab-tour" data-service="tour_guide"', home_html)
        self.assertIn('id="service-type-input" name="service_type" value="pahatud" autocomplete="off"', home_html)

        js = self.client.get("/static/js/app.js").get_data(as_text=True)
        self.assertIn('activateServiceTab("pahatud", { skipRecalculate: true });', js)
        self.assertIn("window.history.replaceState({}, \"\", window.location.pathname);", js)
        self.assertIn('window.addEventListener("pageshow"', js)

    def test_security_blocks_rider_session_hijack_and_co_riders_leak(self):
        r_id = self._create_active_rider(name="Target Rider", phone="09178880001")
        stranger = self.app.test_client()

        # Public co-riders endpoint must require rider auth
        unauth_co = stranger.get("/api/rider/co-riders")
        self.assertEqual(unauth_co.status_code, 401)

        # Providing rider_id + rider_phone must NOT recover or hijack a rider session
        hijack_txns = stranger.get(f"/api/rider/transactions?rider_id={r_id}&rider_phone=09178880001")
        self.assertEqual(hijack_txns.status_code, 400)
        hijack_status = stranger.post(
            "/api/rider/status",
            json={"rider_id": r_id, "rider_phone": "09178880001", "is_online": False},
        )
        self.assertEqual(hijack_status.status_code, 401)

        # Authenticated rider goes online and receives co-riders list without license_no exposed
        self._as_rider(r_id)
        self.assertEqual(self.client.post("/api/rider/status", json={"is_online": True}).status_code, 200)
        auth_co = self.client.get("/api/rider/co-riders")
        self.assertEqual(auth_co.status_code, 200)
        co_list = auth_co.get_json()["co_riders"]
        self.assertGreaterEqual(len(co_list), 1)
        self.assertNotIn("license_no", co_list[0])

    def test_security_blocks_customer_account_takeover_and_blank_email_reset(self):
        # 1. Existing registered customer cannot be overwritten by re-registering same phone
        c1 = self.app.test_client()
        r1 = c1.post(
            "/api/customer/register",
            json={
                "name": "Victim",
                "phone": "09171239991",
                "email": "victim9991@example.com",
                "password": "VictimPassword1",
                "barangay": "Poblacion",
            },
        )
        self.assertEqual(r1.status_code, 200)

        attacker = self.app.test_client()
        overwrite = attacker.post(
            "/api/customer/register",
            json={
                "name": "Attacker",
                "phone": "09171239991",
                "email": "attacker9991@example.com",
                "password": "AttackerPassword1",
            },
        )
        self.assertEqual(overwrite.status_code, 409)
        self.assertEqual(
            attacker.post("/api/customer/login", json={"phone": "09171239991", "password": "AttackerPassword1"}).status_code,
            401,
        )
        self.assertEqual(
            c1.post("/api/customer/login", json={"phone": "09171239991", "password": "VictimPassword1"}).status_code,
            200,
        )

        # 2. Inline registration during booking cannot overwrite existing account with wrong password
        inline_hijack = attacker.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Attacker",
                "customer_phone": "09171239991",
                "customer_password": "WrongInlinePassword",
                "pickup_address": "Poblacion, Mambajao",
                "dropoff_address": "Yumbing, Mambajao",
            },
        )
        self.assertEqual(inline_hijack.status_code, 401)

        # 3. Inline-registered account with blank email cannot be reset via arbitrary @ email
        c2 = self.app.test_client()
        r_inline = c2.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Inline User",
                "customer_phone": "09171239992",
                "customer_password": "OriginalPassword1",
                "pickup_address": "Poblacion, Mambajao",
                "dropoff_address": "Yumbing, Mambajao",
            },
        )
        self.assertEqual(r_inline.status_code, 201)
        fp_bypass = attacker.post(
            "/api/customer/forgot-password",
            json={
                "phone": "09171239992",
                "email": "arbitrary@example.com",
                "new_password": "HackedPassword1",
            },
        )
        self.assertEqual(fp_bypass.status_code, 400)

        # 4. Nonexistent email containing victim digits must not match phone number
        from db import get_connection, get_customer_by_phone
        conn = get_connection(self.db_path)
        try:
            self.assertIsNone(get_customer_by_phone(conn, "random09171239991@example.com"))
        finally:
            conn.close()

    def test_security_tracking_and_chat_auth_and_csrf_guards(self):
        c1 = self.app.test_client()
        b_res = c1.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Private Pax",
                "customer_phone": "09175554321",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Gaisano Capital Camiguin",
            },
        )
        self.assertEqual(b_res.status_code, 201)
        b_code = b_res.get_json()["booking"]["booking_code"]

        stranger = self.app.test_client()
        # Visiting /track or active-booking?code= must not expose phone or authorize stranger
        track_html = stranger.get(f"/track/{b_code}").get_data(as_text=True)
        self.assertNotIn("09175554321", track_html)

        act_json = stranger.get(f"/api/customer/active-booking?code={b_code}").get_json()
        self.assertTrue(act_json["active"])
        self.assertNotIn("customer_phone", act_json["booking"])

        phone_probe = stranger.get("/api/customer/active-booking?phone=09175554321").get_json()
        self.assertFalse(phone_probe["active"])
        self.assertIsNone(phone_probe["booking"])

        # Stranger cannot read or post spoofed chat via booking_code
        self.assertEqual(stranger.get(f"/api/chat/{b_code}/messages").status_code, 403)
        self.assertEqual(
            stranger.post(f"/api/chat/{b_code}/messages", json={"sender_name": "FakeAdmin", "message": "Hi"}).status_code,
            403,
        )

        # Production CSRF guard blocks Origin: null and Sec-Fetch-Site: cross-site
        prod_app = create_app({"TESTING": False, "DB_PATH": self.db_path})
        prod_client = prod_app.test_client()
        self.assertEqual(
            prod_client.post("/api/customer/login", json={"phone": "x", "password": "y"}, headers={"Origin": "null"}).status_code,
            403,
        )
        self.assertEqual(
            prod_client.post("/api/customer/login", json={"phone": "x", "password": "y"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code,
            403,
        )

    def test_promo_single_deduction_and_group_booking_contracts(self):
        from db import get_connection
        self.app.config["PROMOS_ENABLED"] = True
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "INSERT INTO promo_codes (code, discount_amount, min_fare, max_uses, uses_count, is_active, created_at) "
                "VALUES ('BIG100', 100, 300, 100, 0, 1, '2026-01-01T00:00:00')"
            )
            conn.commit()
        finally:
            conn.close()

        est = self.client.post(
            "/api/fare-estimate",
            json={
                "service_type": "pahatud",
                "pickup_lat": 9.2504, "pickup_lng": 124.7166,
                "dropoff_lat": 9.1394, "dropoff_lng": 124.7942,
            },
        ).get_json()["fare_amount"]

        # 1 rider: discount subtracted once (est - 100)
        b1 = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Promo Solo",
                "customer_phone": "09171110001",
                "pickup_address": "Poblacion, Mambajao",
                "pickup_lat": 9.2504, "pickup_lng": 124.7166,
                "dropoff_address": "Benoni Port",
                "dropoff_lat": 9.1394, "dropoff_lng": 124.7942,
                "promo_code": "BIG100",
                "riders_count": 1,
            },
        ).get_json()["booking"]
        self.assertEqual(b1["discount_amount"], 100.0)
        self.assertEqual(b1["fare_amount"], est - 100.0)

        # 2 riders: group min_fare checks 2*est, discount 100 split across slots (total = 2*est - 100)
        g_res = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Promo Group",
                "customer_phone": "09171110002",
                "pickup_address": "Poblacion, Mambajao",
                "pickup_lat": 9.2504, "pickup_lng": 124.7166,
                "dropoff_address": "Benoni Port",
                "dropoff_lat": 9.1394, "dropoff_lng": 124.7942,
                "promo_code": "BIG100",
                "riders_count": 2,
            },
        ).get_json()
        self.assertEqual(g_res["group_summary"]["total_fare"], round((est * 2) - 100.0, 2))
        self.assertEqual(g_res["total_fare"], g_res["group_summary"]["total_fare"])
        self.assertEqual(g_res["per_rider_fare"], g_res["group_summary"]["per_rider_fare"])
        self.assertEqual(g_res["tracking_url"], f"/track/{g_res['group_code']}")

        # Active booking lookup supports group_code GRP-...
        grp_act = self.client.get(f"/api/customer/active-booking?code={g_res['group_code']}").get_json()
        self.assertTrue(grp_act["active"])
        self.assertTrue(grp_act["is_group"])
        self.assertEqual(grp_act["group_code"], g_res["group_code"])

    def test_verify_rider_qr_page_renders_active_and_not_found(self):
        r_id = self._create_active_rider(name="Verified Carlo", phone="09178881122")
        ok_resp = self.client.get(f"/verify/rider/{r_id}")
        self.assertEqual(ok_resp.status_code, 200)
        html = ok_resp.get_data(as_text=True)
        self.assertIn("Verified Carlo", html)
        self.assertIn(f"CCRC-{r_id:04d}-R", html)
        self.assertNotIn("Rider ID Not Found", html)

        miss_resp = self.client.get("/verify/rider/9999")
        self.assertEqual(miss_resp.status_code, 404)
        miss_html = miss_resp.get_data(as_text=True)
        self.assertIn("Rider ID Not Found", miss_html)
        self.assertIn("CCRC-9999-R", miss_html)

    def test_hinterland_item_notes_consistency_padala_and_error_handling(self):
        # Ordinary Bisaya item_notes like "mainit nga kape" must not trigger hinterland fee
        est = self.client.post(
            "/api/fare-estimate",
            json={
                "service_type": "pabili",
                "pickup_address": "Gaisano Capital Camiguin",
                "dropoff_address": "Poblacion, Mambajao",
                "item_notes": "2 cups mainit nga kape",
            },
        ).get_json()
        bk = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pabili",
                "customer_name": "Coffee Buyer",
                "customer_phone": "09171234568",
                "pickup_address": "Gaisano Capital Camiguin",
                "dropoff_address": "Poblacion, Mambajao",
                "item_notes": "2 cups mainit nga kape",
            },
        ).get_json()
        self.assertEqual(est["breakdown"]["hinterland_fee"], 0.0)
        self.assertEqual(bk["breakdown"]["hinterland_fee"], 0.0)
        self.assertEqual(est["fare_amount"], bk["booking"]["fare_amount"])

        # Errand surcharges are stripped for pahatud passenger rides
        pax_est = self.client.post(
            "/api/fare-estimate",
            json={
                "service_type": "pahatud",
                "pickup_address": "Gaisano Capital Camiguin",
                "dropoff_address": "Poblacion, Mambajao",
                "is_large_store": True,
                "extra_stores_count": 3,
            },
        ).get_json()
        self.assertEqual(pax_est["breakdown"]["queuing_fee"], 0.0)
        self.assertEqual(pax_est["breakdown"]["extra_stores_fee"], 0.0)

        # padala includes pasugo_service_fee in calculate_fare
        padala_fare, _, padala_bd = calculate_fare(2.0, "padala", {"base_fare": "40", "pasugo_service_fee": "20"})
        self.assertEqual(padala_bd["service_fee"], 20.0)
        self.assertEqual(padala_fare, 60.0)

        # Invalid int params do not 500
        self.assertEqual(self.client.post("/api/fare-estimate", json={"extra_stores_count": "abc"}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/chat/{bk['booking']['booking_code']}/messages?after=abc").status_code, 200)

    def test_backup_restore_preserves_receipts_concurrency_and_unbounded_totals(self):
        from db import (
            accept_booking_for_group_slot,
            create_booking,
            export_full_backup,
            get_booking_by_code,
            get_connection,
            record_transaction,
            restore_full_backup,
            update_booking_status,
        )
        r_id = self._create_active_rider(name="Stats Rider", phone="09176667788")
        r2_id = self._create_active_rider(name="Group Peer Rider", phone="09176667789")

        # 1. Receipt & purchase_amount preserved across backup export/restore
        b_res = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pabili",
                "customer_name": "Receipt Pax",
                "customer_phone": "09176661111",
                "pickup_address": "Gaisano Capital Camiguin",
                "dropoff_address": "Poblacion, Mambajao",
                "item_notes": "groceries",
            },
        ).get_json()["booking"]
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "UPDATE bookings SET receipt_url = '/media/receipt_check.png', purchase_amount = 345.50 WHERE id = ?",
                (b_res["id"],),
            )
            conn.commit()
            backup = export_full_backup(conn)
            restore_full_backup(conn, backup, wipe_existing=True)
            conn.commit()
            restored = get_booking_by_code(conn, b_res["booking_code"])
            self.assertEqual(restored["receipt_url"], "/media/receipt_check.png")
            self.assertEqual(float(restored["purchase_amount"]), 345.50)

            # 2. update_booking_status cannot overwrite completed -> cancelled
            self.assertTrue(update_booking_status(conn, b_res["id"], "completed"))
            self.assertFalse(update_booking_status(conn, b_res["id"], "cancelled"))
            self.assertEqual(get_booking_by_code(conn, b_res["booking_code"])["status"], "completed")
            conn.commit()
        finally:
            conn.close()

        # 3. Group slot deduplication inside accept_booking
        grp_res = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "riders_count": 2,
                "customer_name": "Group Check",
                "customer_phone": "09176662222",
                "pickup_address": "Poblacion, Mambajao",
                "dropoff_address": "Benoni Port",
            },
        ).get_json()["bookings"]

        conn = get_connection(self.db_path)
        try:
            ok1, _, _ = accept_booking_for_group_slot(conn, grp_res[0]["id"], r_id)
            ok2, _, _ = accept_booking_for_group_slot(conn, grp_res[1]["id"], r_id)
            ok3, _, _ = accept_booking_for_group_slot(conn, grp_res[1]["id"], r2_id)
            self.assertTrue(ok1)
            self.assertFalse(ok2)
            self.assertTrue(ok3)

            # 4. >50 transactions and bookings are NOT capped at 50 in rider/admin summaries
            for _ in range(60):
                bk_row = create_booking(conn, "pahatud", "Pax", "09170000000", "A", None, None, "B", None, None, fare_amount=100.0)
                conn.execute("UPDATE bookings SET status = 'completed', rider_id = ? WHERE id = ?", (r_id, bk_row["id"]))
                bk_row["rider_id"] = r_id
                record_transaction(conn, bk_row, status="completed")
            conn.commit()
        finally:
            conn.close()

        self._as_rider(r_id)
        tx_res = self.client.get("/api/rider/transactions").get_json()
        self.assertGreaterEqual(tx_res["all_time_earnings"], 6000.0)
        self.assertGreaterEqual(tx_res["total_transactions"], 60)

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('<div class="kpi-val" style="color:#0284c7;">61</div>', admin_html)

    def test_frontend_bugfix_guards_present(self):
        with self.client.get("/static/js/rider.js") as r:
            rider_js = r.get_data(as_text=True)
        self.assertIn("riderChatPollTimer = null;", rider_js)
        self.assertIn("jobInProgressBtn.textContent = origLabel;", rider_js)

        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('<button type="button" id="active-job-call-btn" class="btn', rider_html)

        with self.client.get("/static/js/app.js") as a:
            app_js = a.get_data(as_text=True)
        self.assertIn('typeof L !== "undefined"', app_js)
        self.assertIn("osrmAbortCtrl.abort();", app_js)

        with self.client.get("/sw.js") as s:
            sw_js = s.get_data(as_text=True)
        self.assertIn("NO_CACHE_EXACT", sw_js)
        self.assertIn('"/media/"', sw_js)

    def test_one_click_install_app_cross_device_ui_and_manifest(self):
        # 1. Manifest exposes proper PWA MIME type, scope, id, prefer_related_applications=false, and separate any/maskable icons
        m_resp = self.client.get("/manifest.webmanifest")
        self.assertEqual(m_resp.status_code, 200)
        self.assertIn("application/manifest+json", m_resp.content_type)
        manifest = m_resp.get_json()
        self.assertEqual(manifest["id"], "/")
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["orientation"], "any")
        self.assertIs(manifest["prefer_related_applications"], False)
        purposes = {ic["purpose"] for ic in manifest["icons"]}
        self.assertEqual(purposes, {"any", "maskable"})

        # 2. Customer home exposes a single floating Install App button (no duplicate header/hero button) + Android/iOS/PC install modal
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertEqual(home_html.count('id="install-app-btn"'), 1)
        self.assertEqual(len(re.findall(r'class="[^"]*\bccrc-install-btn\b[^"]*"', home_html)), 1)
        self.assertIn("ccrc-install-fab", home_html)
        self.assertNotIn('id="hero-install-app-btn"', home_html)
        header_html = home_html.split("<header", 1)[1].split("</header>", 1)[0]
        self.assertNotIn('id="install-app-btn"', header_html)
        self.assertIn('id="ccrc-install-modal"', home_html)
        self.assertIn('id="ccrc-install-open-chrome-btn"', home_html)
        self.assertIn("package=com.android.chrome", home_html)
        self.assertIn("ccrcTriggerInstallApp", home_html)
        self.assertIn("__ccrcDeferredInstallPrompt", home_html)
        self.assertIn('ev.target.closest("#install-app-btn, .ccrc-install-btn, #ccrc-install-modal")', home_html)
        self.assertIn("/static/css/style.css?v=37", home_html)
        self.assertIn('id="ccrc-inst-tab-android"', home_html)
        self.assertIn('id="ccrc-inst-tab-ios"', home_html)
        self.assertIn('id="ccrc-inst-tab-pc"', home_html)
        self.assertIn('id="ccrc-install-modal-direct-btn"', home_html)

        # 3. Rider portal relies on the single floating Install App button (no duplicates on login or quick dock)
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertEqual(rider_html.count('id="install-app-btn"'), 1)
        self.assertEqual(len(re.findall(r'class="[^"]*\bccrc-install-btn\b[^"]*"', rider_html)), 1)
        self.assertNotIn('id="rider-auth-install-btn"', rider_html)
        self.assertNotIn('id="rider-install-app-btn"', rider_html)

        # 4. CSS positions the single Install button as a floating FAB, pulses when ready, lifts above mobile docks, and hides it in standalone/print/map modes
        with self.client.get("/static/css/style.css") as c:
            css = c.get_data(as_text=True)
        norm_css = css.replace("\r\n", "\n")
        self.assertIn(".btn-install.ccrc-install-fab {\n  position: fixed;", norm_css)
        self.assertIn("@keyframes ccrcInstallReadyPulse", norm_css)
        self.assertIn("body.ccrc-has-broadcast-dock .btn-install.ccrc-install-fab", norm_css)
        self.assertIn("body.rh-has-active-trip .btn-install.ccrc-install-fab", norm_css)
        self.assertIn(".ccrc-install-btn, .ccrc-install-fab {\n    display: none !important;", norm_css)
        self.assertIn(".ccrc-install-fab,\n  .ccrc-chat-fab,", norm_css)

    def test_auto_update_build_version_sync_across_health_sw_and_html(self):
        build_id = self.app.config.get("APP_BUILD_ID")
        self.assertTrue(build_id and len(build_id) >= 8)

        health = self.client.get("/api/health").get_json()
        self.assertEqual(health.get("version"), build_id)

        with self.client.get("/sw.js") as s:
            sw_body = s.get_data(as_text=True)
        self.assertIn(f'ccrc-pwa-v28-{build_id}', sw_body)

        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn(f'<meta name="app-version" content="{build_id}">', home_html)
        self.assertIn(f'/static/css/style.css?v=37&amp;b={build_id}', home_html)
        self.assertIn("checkForAppUpdate", home_html)

    def test_admin_hamburger_menu_drawer_and_professional_shell(self):
        # 1. Unauthenticated /admin shows verification screen without drawer or menu toggle
        anon_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-login-form"', anon_html)
        self.assertNotIn('id="admin-menu-toggle"', anon_html)
        self.assertNotIn('id="admin-nav-drawer"', anon_html)

        # 2. Authenticated /admin renders 3-line hamburger trigger, slide-out drawer, and all sections
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('id="admin-menu-toggle"', html)
        self.assertIn('class="admin-hamburger-lines"', html)
        self.assertIn('id="admin-inline-menu-btn"', html)
        self.assertIn('id="bottom-admin-menu-btn"', html)
        self.assertIn('id="admin-nav-drawer"', html)
        self.assertIn('id="admin-nav-backdrop"', html)
        self.assertIn("window.toggleAdminDrawer = function", html)
        self.assertIn("window.openAdminDrawer = function", html)
        self.assertIn("window.closeAdminDrawer = function", html)

        drawer_html = html.split('id="admin-nav-drawer"', 1)[1].split("</aside>", 1)[0]
        for tab_key, label in (
            ("riders", "Club Riders"),
            ("bookings", "Live Bookings"),
            ("ledger", "Transactions Ledger"),
            ("customers", "Passengers"),
            ("settings", "Taripa &amp; Backup"),
        ):
            self.assertIn(f'data-tab="{tab_key}"', drawer_html)
            self.assertIn(label, drawer_html)
        self.assertIn("Share App QR", drawer_html)
        self.assertIn("Log Out Admin", drawer_html)

    def test_trip_status_heading_popup_for_customer_and_rider(self):
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Popup Test Pax",
            "customer_phone": "09175559900",
            "pickup_address": "Balbagon Port",
            "dropoff_address": "Mambajao Public Market",
            "service_type": "pahatud",
        }).get_json()["booking"]

        for route in ("/", "/rider", f"/track/{bk['booking_code']}"):
            html = self.client.get(route).get_data(as_text=True)
            self.assertIn('id="ccrc-trip-status-popup"', html)
            self.assertIn("window.ccrcShowTripStatusPopup = function", html)
            self.assertIn("window.ccrcCloseTripStatusPopup = function", html)

        with self.client.get("/static/js/track.js") as t:
            track_js = t.get_data(as_text=True)
        self.assertIn("function maybeShowCustomerTripPopup", track_js)
        self.assertIn("Rider Is Heading to Destination!", track_js)

        with self.client.get("/static/js/app.js") as a:
            app_js = a.get_data(as_text=True)
        self.assertIn("window.ccrcShowTripStatusPopup", app_js)
        self.assertIn("Rider Is Heading to Destination!", app_js)

        with self.client.get("/static/js/rider.js") as r:
            rider_js = r.get_data(as_text=True)
        self.assertIn("function showRiderTripStatusPopup", rider_js)
        self.assertIn("Booking Accepted — Heading to Destination!", rider_js)
        self.assertIn("You Are Heading to Destination!", rider_js)
        self.assertIn("Accepted • Heading to Destination", rider_js)

        with self.client.get("/static/css/style.css") as c:
            css = c.get_data(as_text=True)
        self.assertIn(".ccrc-trip-popup-backdrop", css)
        self.assertIn(".ccrc-trip-popup-card", css)

    def test_post_trip_auto_receipt_popup_and_png_download(self):
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Receipt Test Pax",
            "customer_phone": "09175559911",
            "pickup_address": "Balbagon Port, Mambajao",
            "dropoff_address": "Paras Beach Resort, Yumbing",
            "service_type": "pahatud",
        }).get_json()["booking"]

        # Shared Canvas PNG receipt generator + Global Receipt Modal on customer, rider, history, and track pages
        for route in ("/", "/rider", "/history", f"/track/{bk['booking_code']}"):
            html = self.client.get(route).get_data(as_text=True)
            self.assertIn("window.ccrcDownloadReceiptPng = async function", html)
            self.assertIn("window.ccrcFormatReceiptDateTime = function", html)
            self.assertIn('id="ccrc-global-receipt-modal"', html)
            self.assertIn("window.ccrcOpenGlobalReceiptModal = function", html)

        # Customer tracking receipt modal elements
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        for token in (
            'id="delivered-open-receipt-btn"',
            'id="customer-receipt-paper"',
            'id="modal-receipt-status-pill"',
            'id="modal-receipt-datetime"',
            'id="modal-receipt-pickup"',
            'id="modal-receipt-dropoff"',
            'id="customer-download-receipt-btn"',
            'id="receipt-open-rate-btn"',
            "Download Receipt (PNG)",
        ):
            self.assertIn(token, track_html)

        # Rider receipt modal & quick-reopen banner elements
        rider_html = self.client.get("/rider").get_data(as_text=True)
        for token in (
            'id="rider-last-receipt-bar"',
            'id="rider-reopen-last-receipt-btn"',
            'id="rider-receipt-paper"',
            'id="r-modal-status-pill"',
            'id="r-modal-datetime"',
            'id="r-modal-pickup"',
            'id="r-modal-dropoff"',
            'id="rider-download-receipt-btn"',
            "Download Receipt (PNG)",
        ):
            self.assertIn(token, rider_html)

        # JS auto-popup & PNG download hooks
        with self.client.get("/static/js/track.js") as t:
            track_js = t.get_data(as_text=True)
        for token in (
            "function maybeAutoOpenCustomerReceipt",
            "window.openCustomerReceiptModal",
            "window.closeCustomerReceiptModal",
            "window.ccrcDownloadReceiptPng",
        ):
            self.assertIn(token, track_js)

        with self.client.get("/static/js/rider.js") as r:
            rider_js = r.get_data(as_text=True)
        for token in (
            "function openRiderReceiptModal",
            "openRiderReceiptModal(completedJob)",
            "window.ccrcDownloadReceiptPng",
            "rider-txn-receipt-btn",
        ):
            self.assertIn(token, rider_js)

        with self.client.get("/static/js/app.js") as a:
            app_js = a.get_data(as_text=True)
        self.assertIn("ccrcOpenGlobalReceiptModal", app_js)
        self.assertIn("recent_completed_booking", app_js)

        with self.client.get("/static/css/style.css") as c:
            css = c.get_data(as_text=True)
        for token in (".ccrc-receipt-paper", ".ccrc-receipt-total-bar", ".ccrc-receipt-btn-dl"):
            self.assertIn(token, css)

        # Phone-based recent_completed_booking lookup: works for authenticated owner, blocked for stranger
        from db import get_connection, register_rider, update_booking_status
        conn = get_connection(self.db_path)
        try:
            r_id = register_rider(conn, "Receipt Rider", "09175558899", "pass1234", "Honda Click", "1001-77777", "Mambajao")
            conn.execute("UPDATE bookings SET rider_id = ? WHERE id = ?", (r_id, bk["id"]))
            update_booking_status(conn, bk["id"], "completed")
            conn.commit()
        finally:
            conn.close()

        stranger = self.app.test_client()
        s_resp = stranger.get("/api/customer/active-booking?phone=09175559911").get_json()
        self.assertIsNone(s_resp.get("recent_completed_booking"))

        with self.client.session_transaction() as sess:
            sess["customer_phone"] = "09175559911"
            sess.pop("active_booking_code", None)
        own_resp = self.client.get("/api/customer/active-booking?phone=09175559911").get_json()
        self.assertFalse(own_resp["active"])
        self.assertIsNone(own_resp["booking"])
        self.assertIsNotNone(own_resp.get("recent_completed_booking"))
        self.assertEqual(own_resp["recent_completed_booking"]["booking_code"], bk["booking_code"])
        self.assertEqual(own_resp["recent_completed_booking"]["status"], "completed")

    def test_english_defaults_and_zero_preselected_rating_stars(self):
        # 1. i18n engine defaults to English and includes Cebuano translations for new strings
        i18n_js = self.client.get("/static/js/i18n.js").get_data(as_text=True)
        self.assertIn('return "en";', i18n_js)
        self.assertIn("Tap a star to rate (1–5 stars)", i18n_js)
        self.assertIn("Rider Is Heading to Destination!", i18n_js)

        # 2. Track rating UI starts with 0 stars (empty gray ☆, value="0"), blocks 0-star submit, and uses English chips
        track_js = self.client.get("/static/js/track.js").get_data(as_text=True)
        self.assertIn('value="0"', track_js)
        self.assertIn("Tap a star to rate (1–5 stars)", track_js)
        self.assertIn("Please select a star rating (1–5 stars) before submitting.", track_js)
        self.assertIn("⚠️ Please tap 1 to 5 stars first", track_js)
        for chip in ("😊 Polite & Respectful", "🛵 Safe Driver", "⚡ Fast Pickup", "✨ Clean Bike"):
            self.assertIn(chip, track_js)

        # 3. History page inline rating card starts with 0 stars (empty gray ☆, value="0")
        history_html = self.client.get("/history").get_data(as_text=True)
        self.assertIn('id="history-rating-val-${b.id}" value="0"', history_html)
        self.assertIn("Tap 1–5 stars to rate", history_html)
        self.assertIn("⚠️ Please tap 1 to 5 stars to rate your rider.", history_html)

        # 4. Shared layout, receipts, and popups default cleanly to English
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('<html lang="en">', home_html)
        self.assertIn("Rider Is Heading to Destination!", home_html)
        self.assertIn("OK, Got It", home_html)
        self.assertIn("Thank you for riding with Camiguin Centric Riders Club!", home_html)

    def test_floating_chat_fab_and_popup_modal_for_customer_and_rider(self):
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Chat Fab Pax",
            "customer_phone": "09175559922",
            "pickup_address": "Balbagon Port, Mambajao",
            "dropoff_address": "Paras Beach Resort, Yumbing",
            "service_type": "pahatud",
        }).get_json()["booking"]

        # Customer tracking page renders floating chat FAB + hidden popup modal (not inline above review card)
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        for token in (
            'id="customer-chat-fab"',
            'id="customer-chat-fab-badge"',
            'id="customer-chat-modal"',
            'id="close-customer-chat-btn"',
            'id="chat-section"',
            'id="chat-messages-box"',
            'id="chat-form"',
        ):
            self.assertIn(token, track_html)

        # Rider portal renders floating chat FAB (stacked above requests FAB) + hidden popup modal
        rider_html = self.client.get("/rider").get_data(as_text=True)
        for token in (
            'id="rider-chat-fab"',
            'ccrc-chat-fab--above-requests',
            'id="rider-chat-fab-badge"',
            'id="rider-chat-modal"',
            'id="close-rider-chat-btn"',
            'id="active-job-chat-btn"',
            'id="rider-chat-messages-box"',
            'id="rider-chat-form"',
        ):
            self.assertIn(token, rider_html)

        # JS open/close hooks and unread badge counters
        with self.client.get("/static/js/track.js") as t:
            track_js = t.get_data(as_text=True)
        for token in ("window.openCustomerChatModal", "window.closeCustomerChatModal", "renderCustomerChatUnreadBadge"):
            self.assertIn(token, track_js)

        with self.client.get("/static/js/rider.js") as r:
            rider_js = r.get_data(as_text=True)
        for token in ("window.openRiderChatModal", "window.closeRiderChatModal", "renderRiderChatUnreadBadge"):
            self.assertIn(token, rider_js)

        with self.client.get("/static/css/style.css") as c:
            css = c.get_data(as_text=True)
        for token in (".ccrc-chat-fab", ".ccrc-chat-fab--above-requests", ".ccrc-chat-fab-badge", ".ccrc-chat-modal-card"):
            self.assertIn(token, css)

    def test_chat_photo_upload_and_inline_image_rendering(self):
        import base64
        r_id = self._create_active_rider(name="Rider Photo", phone="09170000091")
        bk = self.client.post("/api/bookings", json={
            "customer_name": "Photo Pax",
            "customer_phone": "09175559933",
            "pickup_address": "Jollibee Camiguin, Mambajao",
            "dropoff_address": "Paras Beach Resort, Yumbing",
            "service_type": "pabili",
            "item_notes": "1 Chickenjoy bucket",
        }).get_json()["booking"]
        code = bk["booking_code"]

        # Valid 1x1 PNG data URL
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        png_data_url = "data:image/png;base64," + base64.b64encode(tiny_png).decode("ascii")

        # Stranger blocked (403)
        stranger = self.app.test_client()
        self.assertEqual(
            stranger.post(f"/api/chat/{bk['id']}/photo", json={"image": png_data_url}).status_code,
            403,
        )

        # Rider accepts and sends a non-image -> rejected (400)
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        bad_payload = "data:image/png;base64," + base64.b64encode(b"not-a-real-image").decode("ascii")
        self.assertEqual(
            self.client.post(f"/api/chat/{bk['id']}/photo", json={"image": bad_payload}).status_code,
            400,
        )

        # Rider sends valid photo with caption -> saved to /media/ and posted into chat
        res = self.client.post(
            f"/api/chat/{bk['id']}/photo",
            json={"image": png_data_url, "caption": "Order ready for delivery"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["success"])
        self.assertTrue(body["photo_url"].startswith("/media/chat_"))
        self.assertIn(body["photo_url"], body["message"]["message"])
        self.assertEqual(body["message"]["sender_name"], "Rider Photo")

        # Media file serves cleanly as image
        img_resp = self.client.get(body["photo_url"])
        self.assertEqual(img_resp.status_code, 200)
        self.assertTrue((img_resp.mimetype or "").startswith("image/"))

        # Templates & JS wire inline renderer, lightbox, and camera upload controls
        self._as_no_rider()
        track_html = self.client.get(f"/track/{code}").get_data(as_text=True)
        for token in (
            'id="ccrc-img-lightbox"',
            "window.ccrcRenderChatMessageHtml = function",
            "window.ccrcOpenImageLightbox = function",
            'id="customer-chat-photo-btn"',
            'id="customer-chat-photo-input"',
        ):
            self.assertIn(token, track_html)

        rider_html = self.client.get("/rider").get_data(as_text=True)
        for token in ('id="rider-chat-photo-btn"', 'id="rider-chat-photo-input"'):
            self.assertIn(token, rider_html)

        with self.client.get("/static/js/track.js") as t:
            self.assertIn("ccrcRenderChatMessageHtml", t.get_data(as_text=True))
        with self.client.get("/static/js/rider.js") as r:
            self.assertIn("ccrcRenderChatMessageHtml", r.get_data(as_text=True))
        with self.client.get("/static/css/style.css") as c:
            css = c.get_data(as_text=True)
            self.assertIn(".chat-inline-img", css)
            self.assertIn(".ccrc-img-lightbox", css)

    def test_surprise_delivery_service_pricing_booking_and_ui(self):
        """Surprise Delivery (cake, flowers, gifts) defaults to standard road fare with optional careful handling fee."""
        # 1. Home page shows Surprise Delivery tab, banner, and optional careful handling checkbox
        home_html = self.client.get("/").get_data(as_text=True)
        for token in (
            'data-service="surprise"',
            'Surprise Delivery',
            'id="surprise-delivery-banner"',
            'id="surprise-extra-fields"',
            'id="surprise-recipient-name"',
            'id="surprise-card-message"',
            'id="surprise-keep-secret"',
            'id="surprise-careful-handling"',
            'SURPRISE DELIVERY (Standard Fare · Optional Care)',
        ):
            self.assertIn(token, home_html)

        # 2. Default Surprise Delivery estimate has ₱0 extra handling fee (standard road fare + optional extra store)
        est_res = self.client.post("/api/fare-estimate", json={
            "service_type": "surprise",
            "road_km": 2.0,
            "pickup_lat": 9.2531,
            "pickup_lng": 124.7166,
            "dropoff_lat": 9.2485,
            "dropoff_lng": 124.7120,
            "extra_stores_count": 1,
        })
        self.assertEqual(est_res.status_code, 200)
        est = est_res.get_json()
        self.assertEqual(est["service_type"], "surprise")
        self.assertEqual(est["breakdown"]["service_fee"], 0.0)
        self.assertEqual(est["breakdown"]["extra_stores_fee"], 20.0)
        # Base 40 + 0 surprise + 20 extra store = 60
        self.assertEqual(est["fare_amount"], 60.0)

        # 3. Opting into optional Careful Handling adds default ₱50 (and Admin can customize it)
        est_care = self.client.post("/api/fare-estimate", json={
            "service_type": "surprise",
            "road_km": 2.0,
            "pickup_lat": 9.2531,
            "pickup_lng": 124.7166,
            "dropoff_lat": 9.2485,
            "dropoff_lng": 124.7120,
            "surprise_careful_handling": True,
        }).get_json()
        self.assertEqual(est_care["breakdown"]["service_fee"], 50.0)
        self.assertEqual(est_care["fare_amount"], 90.0)

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        adm_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('name="surprise_service_fee"', adm_html)
        upd = self.client.post("/api/admin/settings", json={"surprise_service_fee": "65"})
        self.assertEqual(upd.status_code, 200)
        with self.client.session_transaction() as sess:
            sess.pop("is_admin", None)
            sess.pop("admin_ts", None)

        est2 = self.client.post("/api/fare-estimate", json={
            "service_type": "surprise_delivery",
            "road_km": 2.0,
            "pickup_lat": 9.2531,
            "pickup_lng": 124.7166,
            "dropoff_lat": 9.2485,
            "dropoff_lng": 124.7120,
            "surprise_careful_handling": True,
        }).get_json()
        self.assertEqual(est2["service_type"], "surprise")
        self.assertEqual(est2["breakdown"]["service_fee"], 65.0)
        self.assertEqual(est2["fare_amount"], 105.0)

        # 4. Creating a Birthday Cake & Flowers surprise booking (without optional handling) keeps standard fare & structured notes
        r_id = self._create_active_rider(name="Rider Surprise", phone="09174442211")
        create_res = self.client.post("/api/bookings", json={
            "service_type": "surprise",
            "customer_name": "Jun Customer",
            "customer_phone": "09178881122",
            "pickup_address": "Mambajao Bakery & Flower Shop",
            "dropoff_address": "Poblacion, Mambajao",
            "road_km": 2.0,
            "estimated_budget": 1200,
            "extra_stores_count": 1,
            "surprise_occasion": "🎂 Birthday",
            "surprise_mode": "buy",
            "surprise_recipient_name": "Mama Elena",
            "surprise_recipient_phone": "09179990011",
            "surprise_message": "Happy Birthday Mama! Love from Cebu",
            "surprise_keep_secret": True,
            "surprise_careful_handling": False,
            "item_notes": "Chocolate cake + 1 dozen red roses",
        })
        self.assertEqual(create_res.status_code, 201)
        bk = create_res.get_json()["booking"]
        self.assertEqual(bk["service_type"], "surprise")
        self.assertEqual(bk["fare_amount"], 60.0)
        self.assertIn("[🎁 SURPRISE: 🎂 Birthday]", bk["item_notes"])
        self.assertIn("Recipient: Mama Elena (09179990011)", bk["item_notes"])
        self.assertIn('Card Message: "Happy Birthday Mama! Love from Cebu"', bk["item_notes"])
        self.assertIn("Keep Secret Until Arrival", bk["item_notes"])
        self.assertNotIn("Extra Careful Handling Requested", bk["item_notes"])
        self.assertIn("Chocolate cake + 1 dozen red roses", bk["item_notes"])

        # Tracking page renders Surprise Delivery header & structured details box
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn("🎁 Surprise Delivery", track_html)
        self.assertIn("Mama Elena", track_html)
        self.assertIn("Surprise Delivery Details &amp; Instructions", track_html)

        # Rider accepts and records cake & flowers purchased amount
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)
        purch_res = self.client.post(
            f"/api/bookings/{bk['id']}/purchase",
            json={"amount": 1150.50},
        )
        self.assertEqual(purch_res.status_code, 200)
        self.assertAlmostEqual(purch_res.get_json()["purchase_amount"], 1150.50, places=2)

    def test_rider_fare_discount_hangyo_and_receipt_sync(self):
        """Assigned rider can grant a passenger discount / hangyo (e.g. ₱83 -> ₱80) synced live to chat, tracking, receipt, and ledger."""
        r_id = self._create_active_rider(name="Rider Hangyo", phone="09173339988")
        other_rid = self._create_active_rider(name="Other Rider", phone="09173339977")

        # 4.39 km -> 40 + (2.39 * 18) = 83.02 -> rounded to ₱83
        bk = self.client.post("/api/bookings", json={
            "service_type": "pahatud",
            "customer_name": "Juan Passenger",
            "customer_phone": "09179991122",
            "pickup_address": "Mambajao Public Market",
            "dropoff_address": "Yumbing, Mambajao",
            "road_km": 4.39,
        }).get_json()["booking"]
        self.assertEqual(bk["fare_amount"], 83.0)

        # Stranger / unassigned rider cannot apply discount (403)
        self.assertEqual(
            self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 80}).status_code,
            403,
        )
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept").status_code, 200)

        self._as_rider(other_rid)
        self.assertEqual(
            self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 80}).status_code,
            403,
        )

        # Assigned rider cannot overcharge above original ₱83 (400)
        self._as_rider(r_id)
        over_res = self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 90})
        self.assertEqual(over_res.status_code, 400)

        # Assigned rider applies ₱83 -> ₱80 (-₱3 hangyo discount)
        disc_res = self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 80})
        self.assertEqual(disc_res.status_code, 200)
        body = disc_res.get_json()
        self.assertEqual(body["original_fare"], 83.0)
        self.assertEqual(body["discount_amount"], 3.0)
        self.assertEqual(body["fare_amount"], 80.0)

        # Idempotent adjustment against original ₱83 (discount_amount=5 -> ₱78, then back to final_fare=80 -> ₱80)
        disc2 = self.client.post(f"/api/bookings/{bk['id']}/discount", json={"discount_amount": 5}).get_json()
        self.assertEqual(disc2["fare_amount"], 78.0)
        self.assertEqual(disc2["discount_amount"], 5.0)
        disc3 = self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 80}).get_json()
        self.assertEqual(disc3["fare_amount"], 80.0)
        self.assertEqual(disc3["discount_amount"], 3.0)

        # Tracking page & API reflect ₱80 fare + ₱3 discount, and system chat message notifies customer
        self._as_no_rider()
        track_data = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()["booking"]
        self.assertEqual(track_data["fare_amount"], 80.0)
        self.assertEqual(track_data["discount_amount"], 3.0)
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn("id=\"track-discount-badge\"", track_html)
        self.assertIn("Original Fare:", track_html)
        self.assertIn("Fare Discount:", track_html)

        # Rider completes trip -> transaction ledger records final ₱80 & closed trip rejects further discount edits
        self._as_rider(r_id)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "in_progress"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "completed"}).status_code, 200)
        self.assertEqual(
            self.client.post(f"/api/bookings/{bk['id']}/discount", json={"final_fare": 70}).status_code,
            400,
        )
        txns = self.client.get("/api/rider/transactions").get_json()["transactions"]
        self.assertEqual(txns[0]["amount"], 80.0)

    def test_customer_saved_places_crud_and_isolation(self):
        # Guest receives unauthenticated empty list on GET and 401 on POST
        guest_get = self.client.get("/api/customer/saved-places")
        self.assertEqual(guest_get.status_code, 200)
        self.assertFalse(guest_get.get_json()["authenticated"])
        self.assertEqual(guest_get.get_json()["saved_places"], [])
        self.assertEqual(
            self.client.post("/api/customer/saved-places", json={"label": "Home", "address": "Poblacion, Mambajao"}).status_code,
            401,
        )

        # Register & sign in Customer A
        reg_a = self.client.post("/api/customer/register", json={
            "name": "Maria Saved",
            "phone": "09178880011",
            "email": "maria.saved@example.com",
            "password": "password123",
            "barangay": "Mambajao",
        })
        self.assertIn(reg_a.status_code, (200, 201))

        # Save Home and Work
        add_home = self.client.post("/api/customer/saved-places", json={
            "label": "Home",
            "icon": "🏠",
            "address": "Purok 2, Agoho, Mambajao",
            "lat": 9.248,
            "lng": 124.696,
        })
        self.assertEqual(add_home.status_code, 201)
        home_id = add_home.get_json()["place"]["id"]

        add_work = self.client.post("/api/customer/saved-places", json={
            "label": "Work",
            "icon": "🏢",
            "address": "Mambajao Public Market",
            "lat": 9.2531,
            "lng": 124.7166,
        })
        self.assertEqual(add_work.status_code, 201)

        # Upsert Home (same label case-insensitive) updates in place without duplicate
        upd_home = self.client.post("/api/customer/saved-places", json={
            "label": "home",
            "icon": "🏠",
            "address": "Purok 4, Yumbing, Mambajao",
            "lat": 9.244,
            "lng": 124.662,
        })
        self.assertEqual(upd_home.status_code, 201)
        places_a = self.client.get("/api/customer/saved-places").get_json()["saved_places"]
        self.assertEqual(len(places_a), 2)
        self.assertTrue(any(p["address"] == "Purok 4, Yumbing, Mambajao" for p in places_a))

        # Customer B cannot see or delete Customer A's saved places
        other = self.app.test_client()
        reg_b = other.post("/api/customer/register", json={
            "name": "Other User",
            "phone": "09178880022",
            "email": "other.saved@example.com",
            "password": "password123",
            "barangay": "Mahinog",
        })
        self.assertIn(reg_b.status_code, (200, 201))
        self.assertEqual(other.get("/api/customer/saved-places").get_json()["saved_places"], [])
        self.assertEqual(other.delete(f"/api/customer/saved-places/{home_id}").status_code, 404)

        # Customer A can delete their own place
        del_res = self.client.delete(f"/api/customer/saved-places/{home_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(len(del_res.get_json()["saved_places"]), 1)

        # Verify UI hooks present on Home & History templates
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="saved-places-bar"', home_html)
        self.assertIn('id="rebook-loaded-banner"', home_html)
        hist_html = self.client.get("/history").get_data(as_text=True)
        self.assertIn("history-rebook-btn", hist_html)
        self.assertIn("Book Again", hist_html)

    def test_rider_arrived_at_pickup_and_live_eta_tracking(self):
        r1 = self._create_active_rider(name="Rider ETA", phone="09179990011")
        r2 = self._create_active_rider(name="Other Rider", phone="09179990022")

        bk_res = self.client.post("/api/bookings", json={
            "customer_name": "Pax ETA",
            "customer_phone": "09175559901",
            "pickup_address": "Balbagon Port",
            "pickup_lat": 9.2439,
            "pickup_lng": 124.7379,
            "dropoff_address": "Mambajao Public Market",
            "dropoff_lat": 9.2531,
            "dropoff_lng": 124.7166,
            "service_type": "pahatud",
        })
        self.assertEqual(bk_res.status_code, 201)
        bk = bk_res.get_json()["booking"]

        # Unauthenticated / broadcast state cannot mark arrived
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/arrived", json={}).status_code, 403)

        # Rider 1 accepts and streams GPS near pickup
        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept", json={}).status_code, 200)
        self.assertEqual(self.client.post("/api/rider/location", json={"lat": 9.2480, "lng": 124.7250}).status_code, 200)

        # Wrong rider cannot mark arrived (403)
        self._as_rider(r2)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/arrived", json={}).status_code, 403)

        # Track API reports live distance + ETA minutes before arrival
        self._as_no_rider()
        t_pre = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()
        self.assertIsNotNone(t_pre["distance_to_pickup_km"])
        self.assertIsNotNone(t_pre["eta_to_pickup_mins"])
        self.assertGreaterEqual(t_pre["eta_to_pickup_mins"], 1)
        self.assertFalse(bool(t_pre["booking"].get("arrived_at")))

        # Assigned rider taps Arrived at Pickup -> persists arrived_at & posts chat alert (idempotent on repeat)
        self._as_rider(r1)
        arr1 = self.client.post(f"/api/bookings/{bk['id']}/arrived", json={})
        self.assertEqual(arr1.status_code, 200)
        arr1_data = arr1.get_json()
        self.assertTrue(arr1_data["newly_marked"])
        self.assertTrue(bool(arr1_data["arrived_at"]))

        arr2 = self.client.post(f"/api/bookings/{bk['id']}/arrived", json={}).get_json()
        self.assertFalse(arr2["newly_marked"])
        self.assertEqual(arr2["arrived_at"], arr1_data["arrived_at"])

        msgs = self.client.get(f"/api/chat/{bk['id']}/messages?after=0").get_json()["messages"]
        arrived_msgs = [m for m in msgs if "arrived at your pickup" in (m.get("message") or "").lower()]
        self.assertEqual(len(arrived_msgs), 1)

        # Customer tracking page & API show Arrived alert & ETA banner
        self._as_no_rider()
        t_arr = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()
        self.assertEqual(t_arr["booking"]["arrived_at"], arr1_data["arrived_at"])
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn('id="track-eta-banner"', track_html)
        self.assertIn("Your Rider Has Arrived at Pickup!", track_html)

        # Once rider transitions to in_progress, further /arrived returns 400 and track API reports dropoff ETA
        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "in_progress"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/arrived", json={}).status_code, 400)
        t_transit = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()
        self.assertIsNotNone(t_transit["eta_to_dropoff_mins"])
        self.assertGreaterEqual(t_transit["eta_to_dropoff_mins"], 1)

        # Rider Hub HTML includes Arrived button
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="job-arrived-btn"', rider_html)

    def test_live_sos_alert_creation_admin_list_and_resolve(self):
        """Phase 2: Live Emergency SOS logs exact GPS (with fallback), notifies chat & Admin Dispatch, and resolves cleanly."""
        r1 = self._create_active_rider("Junrey SOS", "09171110051", "SOS-101")
        created = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Elena Cruz",
                "customer_phone": "09175550051",
                "pickup_address": "Agoho Beach, Mambajao",
                "dropoff_address": "Mambajao Public Market",
                "pickup_lat": 9.2540,
                "pickup_lng": 124.6960,
                "dropoff_lat": 9.2531,
                "dropoff_lng": 124.7166,
            },
        )
        self.assertEqual(created.status_code, 201)
        bk = created.get_json()["booking"]

        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept", json={}).status_code, 200)
        self.assertEqual(self.client.post("/api/rider/location", json={"lat": 9.2522, "lng": 124.7055}).status_code, 200)
        self._as_no_rider()

        # Non-admin cannot view or resolve SOS alerts
        self.assertEqual(self.client.get("/api/admin/sos-alerts").status_code, 403)

        # Passenger triggers Emergency SOS with exact browser GPS + note
        sos_res = self.client.post(
            f"/api/bookings/{bk['booking_code']}/sos",
            json={"lat": 9.25123, "lng": 124.70987, "note": "Need urgent roadside assistance near Agoho"},
        )
        self.assertEqual(sos_res.status_code, 201)
        sos_data = sos_res.get_json()
        self.assertTrue(sos_data["success"])
        self.assertIn("maps.google.com/?q=9.251230,124.709870", sos_data["maps_url"])
        alert_id = sos_data["alert"]["id"]

        # Fallback when client omits coords -> uses live rider GPS
        sos_fb = self.client.post(f"/api/bookings/{bk['booking_code']}/sos", json={"note": "No GPS permission"})
        self.assertEqual(sos_fb.status_code, 201)
        self.assertAlmostEqual(sos_fb.get_json()["alert"]["lat"], 9.2522, places=3)

        # Booking chat received SOS message
        self._as_rider(r1)
        msgs = self.client.get(f"/api/chat/{bk['id']}/messages?after=0").get_json()["messages"]
        self.assertTrue(any("EMERGENCY SOS ALERT" in (m.get("message") or "") for m in msgs))
        self._as_no_rider()

        # Tracking page includes Share Live Trip & Live GPS SOS modal controls
        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn('id="share-trip-modal"', track_html)
        self.assertIn('id="trigger-live-sos-btn"', track_html)
        self.assertIn('id="sos-live-gps-coords"', track_html)

        # Admin sees active SOS alerts via API & /admin SSR banner, then resolves them
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        alerts_list = self.client.get("/api/admin/sos-alerts").get_json()["alerts"]
        self.assertEqual(len(alerts_list), 2)
        self.assertEqual(alerts_list[0]["booking_code"], bk["booking_code"])
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-sos-banner-wrap"', admin_html)
        self.assertIn("Need urgent roadside assistance near Agoho", admin_html)

        self.assertEqual(self.client.post(f"/api/admin/sos-alerts/{alert_id}/resolve").status_code, 200)
        rem = self.client.get("/api/admin/sos-alerts").get_json()["alerts"]
        self.assertEqual(len(rem), 1)
        self.assertEqual(self.client.post(f"/api/admin/sos-alerts/{rem[0]['id']}/resolve").status_code, 200)
        self.assertEqual(len(self.client.get("/api/admin/sos-alerts").get_json()["alerts"]), 0)

    def test_proof_of_handover_photo_upload_and_tracking_display(self):
        """Phase 2: Rider uploads Proof of Handover photo for Surprise Delivery; customer sees verified proof on /track and in chat."""
        r1 = self._create_active_rider("Rico Surprise", "09171110052", "SUR-202")
        r2 = self._create_active_rider("Other Rider", "09171110053", "SUR-203")
        created = self.client.post(
            "/api/bookings",
            json={
                "service_type": "surprise_delivery",
                "customer_name": "Liza Mae",
                "customer_phone": "09175550052",
                "pickup_address": "Goldilocks Mambajao",
                "dropoff_address": "Purok 3, Yumbing, Mambajao",
                "item_notes": "Birthday cake + roses for Nanay Rosa",
            },
        )
        self.assertEqual(created.status_code, 201)
        bk = created.get_json()["booking"]

        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept", json={}).status_code, 200)

        # Tiny valid 1x1 PNG data URL
        tiny_png = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )

        # Wrong rider cannot upload handover photo (403)
        self._as_rider(r2)
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{bk['id']}/handover-photo",
                json={"handover_image": tiny_png, "recipient_name": "Hacker"},
            ).status_code,
            403,
        )

        # Assigned rider uploads handover photo + recipient name
        self._as_rider(r1)
        up = self.client.post(
            f"/api/bookings/{bk['id']}/handover-photo",
            json={"handover_image": tiny_png, "recipient_name": "Nanay Rosa (Celebrant)"},
        )
        self.assertEqual(up.status_code, 200)
        up_data = up.get_json()
        self.assertTrue(up_data["success"])
        self.assertTrue(up_data["handover_photo_url"].startswith("/media/handover_"))
        self.assertEqual(up_data["handover_recipient_name"], "Nanay Rosa (Celebrant)")
        self.assertTrue(bool(up_data["handover_photo_at"]))

        # Uploaded handover image is servable via /media/<fname>
        media_res = self.client.get(up_data["handover_photo_url"])
        self.assertEqual(media_res.status_code, 200)

        # Chat receives inline photo proof message
        msgs = self.client.get(f"/api/chat/{bk['id']}/messages?after=0").get_json()["messages"]
        self.assertTrue(any(up_data["handover_photo_url"] in (m.get("message") or "") for m in msgs))

        # Customer tracking API & SSR page showcase Proof of Handover photo & recipient
        self._as_no_rider()
        t_data = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()
        self.assertEqual(t_data["booking"]["handover_photo_url"], up_data["handover_photo_url"])
        self.assertEqual(t_data["booking"]["handover_recipient_name"], "Nanay Rosa (Celebrant)")

        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn('id="track-handover-card"', track_html)
        self.assertIn("Nanay Rosa (Celebrant)", track_html)
        self.assertIn(up_data["handover_photo_url"], track_html)
        self.assertIn('id="modal-handover-img-wrap"', track_html)

        # Rider Hub HTML includes handover photo card & completion prompt modal
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="active-job-handover-section"', rider_html)
        self.assertIn('id="rider-handover-prompt-modal"', rider_html)

    def test_rider_ewallet_gcash_maya_qr_and_track_display(self):
        """Phase 3: Rider uploads GCash & Maya QR + numbers, exposed live on /track and servable via /media."""
        r1 = self._create_active_rider("Carlo Wallet", "09171110061", "WAL-301")

        # Unauthenticated cannot access rider wallet API
        self.assertEqual(self.client.get("/api/rider/wallet").status_code, 401)
        self.assertEqual(self.client.post("/api/rider/wallet", json={}).status_code, 401)

        tiny_png = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        self._as_rider(r1)
        save_res = self.client.post(
            "/api/rider/wallet",
            json={
                "gcash_number": "0917 888 1122",
                "maya_number": "0918 777 3344",
                "gcash_qr_image": tiny_png,
                "maya_qr_image": tiny_png,
            },
        )
        self.assertEqual(save_res.status_code, 200)
        w = save_res.get_json()["wallet"]
        self.assertEqual(w["gcash_number"], "09178881122")
        self.assertEqual(w["maya_number"], "09187773344")
        self.assertTrue(w["gcash_qr_url"].startswith("/media/wallet_gcash_"))
        self.assertTrue(w["maya_qr_url"].startswith("/media/wallet_maya_"))
        self.assertEqual(self.client.get(w["gcash_qr_url"]).status_code, 200)
        self.assertEqual(self.client.get(w["maya_qr_url"]).status_code, 200)

        # Create booking and assign rider -> /track shows GCash & Maya QR Pay card
        self._as_no_rider()
        created = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Ana Digital",
                "customer_phone": "09175550061",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Mambajao Centro",
                "payment_method": "gcash",
            },
        )
        self.assertEqual(created.status_code, 201)
        bk = created.get_json()["booking"]
        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept", json={}).status_code, 200)
        self._as_no_rider()

        t_json = self.client.get(f"/api/bookings/track/{bk['booking_code']}").get_json()["booking"]
        self.assertEqual(t_json["rider_gcash_number"], "09178881122")
        self.assertEqual(t_json["rider_maya_number"], "09187773344")
        self.assertEqual(t_json["rider_gcash_qr"], w["gcash_qr_url"])
        self.assertEqual(t_json["rider_maya_qr"], w["maya_qr_url"])

        track_html = self.client.get(f"/track/{bk['booking_code']}").get_data(as_text=True)
        self.assertIn('id="track-ewallet-card"', track_html)
        self.assertIn("Scan to Pay Rider Directly", track_html)

        # Clear GCash QR cleanly while keeping Maya QR
        self._as_rider(r1)
        clr = self.client.post("/api/rider/wallet", json={"clear_gcash_qr": True}).get_json()["wallet"]
        self.assertEqual(clr["gcash_qr_url"], "")
        self.assertEqual(clr["maya_qr_url"], w["maya_qr_url"])

    def test_structured_compliment_tags_persisted_and_tallied(self):
        """Phase 3: Quick compliment tags persist on reviews, tally per rider, and appear on /track and /api/reviews."""
        r1 = self._create_active_rider("Miko FiveStar", "09171110062", "BAD-302")

        # Complete two trips and rate with overlapping compliment tags
        codes = []
        for idx, tags in enumerate([
            ["polite", "safe_driver", "great_care", "bogus_invalid_tag"],
            ["polite", "fast_pickup"],
        ], start=1):
            self._as_no_rider()
            c = self.client.post(
                "/api/bookings",
                json={
                    "service_type": "pahatud",
                    "customer_name": f"Passenger {idx}",
                    "customer_phone": f"0917555006{idx + 2}",
                    "pickup_address": "Balbagon Port",
                    "dropoff_address": "Agoho",
                },
            ).get_json()["booking"]
            codes.append(c["booking_code"])
            self._as_rider(r1)
            self.assertEqual(self.client.post(f"/api/bookings/{c['id']}/accept", json={}).status_code, 200)
            self.assertEqual(self.client.post(f"/api/bookings/{c['id']}/status", json={"status": "completed"}).status_code, 200)
            self._as_no_rider()

            # Set session active booking code so customer review is authorized
            with self.client.session_transaction() as sess:
                sess["active_booking_code"] = c["booking_code"]
            rev = self.client.post(
                "/api/reviews",
                json={
                    "booking_id": c["id"],
                    "rider_id": r1,
                    "rating": 5,
                    "comment": f"Awesome ride #{idx}",
                    "compliment_tags": tags,
                    "customer_name": f"Passenger {idx}",
                },
            )
            self.assertEqual(rev.status_code, 201)
            saved_tags = rev.get_json()["review"]["compliment_tags"]
            self.assertNotIn("bogus_invalid_tag", saved_tags)
            self.assertIn("polite", saved_tags)

        # Rider reviews API returns aggregated compliment_badges sorted by count
        rev_data = self.client.get(f"/api/reviews/{r1}").get_json()
        badges = {b["key"]: b["count"] for b in rev_data["compliment_badges"]}
        self.assertEqual(badges.get("polite"), 2)
        self.assertEqual(badges.get("safe_driver"), 1)
        self.assertEqual(badges.get("fast_pickup"), 1)
        self.assertEqual(badges.get("great_care"), 1)
        self.assertEqual(rev_data["compliment_badges"][0]["key"], "polite")

        # Tracking API & SSR page expose rider_compliment_badges
        t_data = self.client.get(f"/api/bookings/track/{codes[-1]}").get_json()
        self.assertEqual(t_data["rider_compliment_badges"][0]["key"], "polite")
        self.assertEqual(t_data["rider_compliment_badges"][0]["count"], 2)
        track_html = self.client.get(f"/track/{codes[-1]}").get_data(as_text=True)
        self.assertIn('id="track-rider-badges"', track_html)
        self.assertIn("Polite &amp; Respectful", track_html)

        # Rider Hub HTML includes My QR Pay & Compliment Wall
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="open-rider-wallet-btn"', rider_html)
        self.assertIn('id="rider-wallet-modal"', rider_html)
        self.assertIn('id="rider-compliment-wall"', rider_html)

    def test_admin_live_ops_map_and_one_click_dispatch_reassign(self):
        """Phase 4: Admin Live Ops snapshot, 1-Click Dispatch/Reassign, transfer tracking, and /admin UI."""
        r1 = self._create_active_rider("Junrey Nearest", "09171110071", "Honda Click 125i")
        r2 = self._create_active_rider("Carlo Backup", "09171110072", "Yamaha NMAX 155")

        # Update rider GPS locations so both appear on Live Ops Map
        self._as_rider(r1)
        self.assertEqual(self.client.post("/api/rider/location", json={"lat": 9.2535, "lng": 124.7150}).status_code, 200)
        self._as_rider(r2)
        self.assertEqual(self.client.post("/api/rider/location", json={"lat": 9.2400, "lng": 124.7000}).status_code, 200)
        self._as_no_rider()

        # Create a waiting broadcast booking with pickup coordinates
        created = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Katrina Ops",
                "customer_phone": "09175550071",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Mambajao Centro",
                "pickup_lat": 9.2540,
                "pickup_lng": 124.7160,
                "dropoff_lat": 9.2520,
                "dropoff_lng": 124.7100,
            },
        )
        self.assertEqual(created.status_code, 201)
        bk = created.get_json()["booking"]

        # Trigger an active SOS alert on this booking
        sos = self.client.post(
            f"/api/bookings/{bk['booking_code']}/sos",
            json={"lat": 9.2540, "lng": 124.7160, "note": "Need quick dispatch assistance"},
        )
        self.assertEqual(sos.status_code, 201)

        # Non-admin must get 403 on live-ops and assign endpoints
        self.assertEqual(self.client.get("/api/admin/live-ops").status_code, 403)
        self.assertEqual(
            self.client.post(f"/api/admin/bookings/{bk['id']}/assign", json={"rider_id": r1}).status_code,
            403,
        )

        # Authenticate as Admin
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        # Live Ops snapshot reflects 2 online available riders, 1 waiting broadcast, 1 active SOS
        snap = self.client.get("/api/admin/live-ops").get_json()
        self.assertTrue(snap["success"])
        self.assertEqual(snap["counts"]["online_available"], 2)
        self.assertEqual(snap["counts"]["on_trip"], 0)
        self.assertEqual(snap["counts"]["waiting_broadcast"], 1)
        self.assertEqual(snap["counts"]["active_sos"], 1)

        # 1-Click Assign moves broadcast -> accepted for Rider 1 and posts dispatch chat message
        assign1 = self.client.post(
            f"/api/admin/bookings/{bk['id']}/assign",
            json={"rider_id": r1, "note": "Nearest rider at Balbagon Port"},
        )
        self.assertEqual(assign1.status_code, 200)
        b1 = assign1.get_json()["booking"]
        self.assertEqual(b1["status"], "accepted")
        self.assertEqual(b1["rider_id"], r1)
        self.assertEqual(b1.get("transfer_count") or 0, 0)

        # Live Ops snapshot now shows 1 available, 1 on_trip, 0 waiting_broadcast
        snap2 = self.client.get("/api/admin/live-ops").get_json()
        self.assertEqual(snap2["counts"]["online_available"], 1)
        self.assertEqual(snap2["counts"]["on_trip"], 1)
        self.assertEqual(snap2["counts"]["waiting_broadcast"], 0)

        # 1-Click Reassign transfers trip from Rider 1 -> Rider 2 with transfer tracking
        assign2 = self.client.post(
            f"/api/admin/bookings/{bk['id']}/assign",
            json={"rider_id": r2, "note": "Rider 1 flat tire"},
        )
        self.assertEqual(assign2.status_code, 200)
        b2 = assign2.get_json()["booking"]
        self.assertEqual(b2["status"], "accepted")
        self.assertEqual(b2["rider_id"], r2)
        self.assertEqual(b2["transfer_count"], 1)
        self.assertEqual(b2["transferred_from_rider_id"], r1)

        # Booking chat contains CCRC Dispatch assignment & reassignment notices
        self._as_rider(r2)
        msgs = self.client.get(f"/api/chat/{bk['id']}/messages?after=0").get_json()["messages"]
        self.assertTrue(any("Club Dispatch assigned" in (m.get("message") or "") for m in msgs))
        self.assertTrue(any("Club Dispatch reassigned" in (m.get("message") or "") for m in msgs))

        # Complete the booking -> Admin cannot reassign completed booking (400)
        self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "completed"}).status_code, 200)
        self._as_no_rider()
        assign_done = self.client.post(
            f"/api/admin/bookings/{bk['id']}/assign",
            json={"rider_id": r1},
        )
        self.assertEqual(assign_done.status_code, 400)

        # /admin SSR HTML renders Phase 4 Live Operations Map, Dispatch Modal & Push Alerts button
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-live-ops-card"', admin_html)
        self.assertIn('id="admin-ops-map"', admin_html)
        self.assertIn('id="admin-dispatch-modal"', admin_html)
        self.assertIn('id="admin-push-toggle-btn"', admin_html)

    def test_vapid_web_push_keys_and_subscription_lifecycle(self):
        """Phase 4: VAPID keypair auto-generation (private key kept hidden), role-auth push subscribe/upsert/unsubscribe, and SW push handler."""
        from db import get_connection, get_push_subscription_counts, get_settings

        # 1. Auto-generate stable P-256 VAPID public key
        vk1 = self.client.get("/api/push/vapid-public-key")
        self.assertEqual(vk1.status_code, 200)
        vk1_json = vk1.get_json()
        self.assertTrue(vk1_json["enabled"])
        pub_key = vk1_json["public_key"]
        self.assertGreater(len(pub_key), 60)

        # Calling again returns the exact same persisted public key
        vk2 = self.client.get("/api/push/vapid-public-key").get_json()
        self.assertEqual(vk2["public_key"], pub_key)

        # Private VAPID keys must NOT be exposed by db.get_settings()
        conn = get_connection(self.db_path)
        try:
            public_settings = get_settings(conn)
            self.assertNotIn("_vapid_private_pem", public_settings)
            self.assertNotIn("_vapid_public_key", public_settings)
        finally:
            conn.close()

        # 2. Role authorization checks on /api/push/subscribe
        sample_sub = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/test-endpoint-001",
            "keys": {"p256dh": "BTestP256dhKeyValue1234567890", "auth": "TestAuthSecret123"},
        }
        self.assertEqual(
            self.client.post("/api/push/subscribe", json={"role": "admin", "subscription": sample_sub}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/push/subscribe", json={"role": "rider", "subscription": sample_sub}).status_code,
            401,
        )

        # 3. Customer subscription succeeds and upserts cleanly on duplicate endpoint
        c_sub = self.client.post(
            "/api/push/subscribe",
            json={
                "role": "customer",
                "customer_phone": "0917 555 0088",
                "booking_code": "CCRC-TEST1",
                "subscription": sample_sub,
            },
        )
        self.assertEqual(c_sub.status_code, 201)
        self.assertEqual(c_sub.get_json()["subscription"]["customer_phone"], "09175550088")

        c_sub_dup = self.client.post(
            "/api/push/subscribe",
            json={
                "role": "customer",
                "customer_phone": "09175550088",
                "booking_code": "CCRC-TEST2",
                "subscription": sample_sub,
            },
        )
        self.assertEqual(c_sub_dup.status_code, 201)
        self.assertEqual(c_sub_dup.get_json()["subscription"]["id"], c_sub.get_json()["subscription"]["id"])

        # 4. Rider & Admin subscriptions save cleanly when authenticated
        r1 = self._create_active_rider("Push Rider", "09171110088", "Honda Beat")
        self._as_rider(r1)
        r_ep = "https://fcm.googleapis.com/fcm/send/test-rider-endpoint-002"
        r_sub = self.client.post(
            "/api/push/subscribe",
            json={"role": "rider", "subscription": {"endpoint": r_ep, "keys": sample_sub["keys"]}},
        )
        self.assertEqual(r_sub.status_code, 201)
        self.assertEqual(r_sub.get_json()["subscription"]["rider_id"], r1)
        self._as_no_rider()

        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()
        a_ep = "https://fcm.googleapis.com/fcm/send/test-admin-endpoint-003"
        a_sub = self.client.post(
            "/api/push/subscribe",
            json={"role": "admin", "subscription": {"endpoint": a_ep, "keys": sample_sub["keys"]}},
        )
        self.assertEqual(a_sub.status_code, 201)

        # Verify subscription counts across all 3 roles
        conn = get_connection(self.db_path)
        try:
            counts = get_push_subscription_counts(conn)
            self.assertEqual(counts["customer"], 1)
            self.assertEqual(counts["rider"], 1)
            self.assertEqual(counts["admin"], 1)
            self.assertEqual(counts["total"], 3)
        finally:
            conn.close()

        # 5. Unsubscribe removes the endpoint cleanly
        unsub = self.client.post("/api/push/unsubscribe", json={"endpoint": r_ep})
        self.assertEqual(unsub.status_code, 200)
        self.assertTrue(unsub.get_json()["deleted"])

        conn = get_connection(self.db_path)
        try:
            counts2 = get_push_subscription_counts(conn)
            self.assertEqual(counts2["rider"], 0)
            self.assertEqual(counts2["total"], 2)
        finally:
            conn.close()

        # 6. Service Worker script serves native background push handler & Rider Hub includes push button
        sw_js = self.client.get("/sw.js").get_data(as_text=True)
        self.assertIn('addEventListener("push"', sw_js)
        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="rider-push-toggle-btn"', rider_html)

    def test_customer_history_returns_saved_ratings_and_compliments(self):
        """Regression: Customer /history API must return saved review_rating, review_comment, compliment labels & already_reviewed."""
        phone = "09175550148"
        self._create_customer(name="Angeline Dangan", phone=phone, password="password123")
        r1 = self._create_active_rider("Jungie Gomez", "09171110099", "Honda Click 125i")

        # Create 2 completed trips for this customer
        bookings = []
        for idx in range(2):
            self._as_no_rider()
            created = self.client.post(
                "/api/bookings",
                json={
                    "service_type": "surprise_delivery" if idx == 0 else "pahatud",
                    "customer_name": "Angeline Dangan",
                    "customer_phone": phone,
                    "pickup_address": "Mr. DIY Camiguin, Mambajao",
                    "dropoff_address": "Bug-ong, Mambajao",
                },
            )
            self.assertEqual(created.status_code, 201)
            bk = created.get_json()["booking"]
            self._as_rider(r1)
            self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/accept", json={}).status_code, 200)
            self.assertEqual(self.client.post(f"/api/bookings/{bk['id']}/status", json={"status": "completed"}).status_code, 200)
            bookings.append(bk)

        # Log in as the customer and rate ONLY the first trip
        self._as_no_rider()
        with self.client.session_transaction() as sess:
            sess["customer_phone"] = phone

        rated_bk = bookings[0]
        unrated_bk = bookings[1]
        rev = self.client.post(
            "/api/reviews",
            json={
                "booking_id": rated_bk["id"],
                "rider_id": r1,
                "rating": 5,
                "comment": "Super buotan ug paspas kaayo!",
                "compliment_tags": ["polite", "great_care"],
                "customer_name": "Angeline Dangan",
            },
        )
        self.assertEqual(rev.status_code, 201)

        # Fetch customer ride history -> rated trip shows already_reviewed=True + stars + comment + tags; unrated shows False
        h_resp = self.client.get(f"/api/customer/history/{phone}")
        self.assertEqual(h_resp.status_code, 200)
        by_id = {b["id"]: b for b in h_resp.get_json()["history"]}

        rated_item = by_id[rated_bk["id"]]
        self.assertTrue(rated_item["already_reviewed"])
        self.assertIsNotNone(rated_item["review_id"])
        self.assertEqual(rated_item["review_rating"], 5)
        self.assertEqual(rated_item["review_comment"], "Super buotan ug paspas kaayo!")
        self.assertEqual(rated_item["review_compliment_tags"], ["polite", "great_care"])
        self.assertIn("😊 Polite & Respectful", rated_item["review_compliment_labels"])
        self.assertIn("🎁 Careful Handling", rated_item["review_compliment_labels"])

        unrated_item = by_id[unrated_bk["id"]]
        self.assertFalse(unrated_item["already_reviewed"])
        self.assertIsNone(unrated_item["review_id"])
        self.assertIsNone(unrated_item["review_rating"])

    def test_system_maintenance_mode_pauses_new_bookings_keeps_active_trips_and_notifies(self):
        """1-Click Maintenance Mode pauses new bookings (503), keeps active trips unaffected, updates /api/advisory, and resumes cleanly."""
        r1 = self._create_active_rider("Junrey Maint", "09171110123", "Honda Click 125i")

        # Create an ongoing active trip BEFORE turning Maintenance Mode ON
        created = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Maria Active",
                "customer_phone": "09175550123",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Mambajao Centro",
            },
        )
        self.assertEqual(created.status_code, 201)
        active_bk = created.get_json()["booking"]
        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{active_bk['id']}/accept", json={}).status_code, 200)
        self._as_no_rider()

        # Non-admin gets 403
        self.assertEqual(self.client.post("/api/admin/maintenance", json={"enabled": True}).status_code, 403)

        # Admin turns Maintenance Mode ON
        with self.client.session_transaction() as sess:
            sess["is_admin"] = True
            sess["admin_ts"] = time.time()

        on_res = self.client.post(
            "/api/admin/maintenance",
            json={
                "enabled": True,
                "title": "System Upgrade in Progress",
                "message": "Upgrading Camiguin dispatch servers. Back in 15 mins!",
                "eta": "Back by 11:45 PM",
                "contact": "0956 459 6949",
                "send_push": True,
            },
        )
        self.assertEqual(on_res.status_code, 200)
        on_data = on_res.get_json()
        self.assertTrue(on_data["maintenance"]["enabled"])
        self.assertEqual(on_data["active_trips_count"], 1)
        self.assertTrue(on_data["push_dispatched"])

        # Public /api/maintenance and /api/advisory expose live maintenance state
        m_pub = self.client.get("/api/maintenance").get_json()["maintenance"]
        self.assertTrue(m_pub["enabled"])
        self.assertEqual(m_pub["eta"], "Back by 11:45 PM")
        self.assertEqual(m_pub["contact"], "0956 459 6949")
        adv_pub = self.client.get("/api/advisory").get_json()
        self.assertTrue(adv_pub["maintenance"]["enabled"])

        # New passenger bookings are cleanly paused with HTTP 503 + hotline
        blocked = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "New Passenger",
                "customer_phone": "09175550999",
                "pickup_address": "Agoho",
                "dropoff_address": "Mambajao",
            },
        )
        self.assertEqual(blocked.status_code, 503)
        blocked_json = blocked.get_json()
        self.assertTrue(blocked_json["maintenance"])
        self.assertIn("0956 459 6949", blocked_json["error"])

        # Existing ongoing trip MUST still work without interruption (arrived + complete + track!)
        self._as_rider(r1)
        self.assertEqual(self.client.post(f"/api/bookings/{active_bk['id']}/arrived", json={}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/bookings/{active_bk['id']}/status", json={"status": "completed"}).status_code, 200)
        self._as_no_rider()
        self.assertEqual(self.client.get(f"/api/bookings/track/{active_bk['booking_code']}").status_code, 200)

        # SSR pages render maintenance UI cleanly
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="customer-maintenance-banner"', home_html)
        self.assertIn("Back by 11:45 PM", home_html)
        self.assertIn("0956 459 6949", home_html)

        rider_html = self.client.get("/rider").get_data(as_text=True)
        self.assertIn('id="rider-maintenance-banner"', rider_html)
        self.assertIn("Ongoing trips stay 100% live", rider_html)

        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-maintenance-card"', admin_html)
        self.assertIn('id="admin-hero-maint-pill"', admin_html)

        # Admin turns Maintenance Mode OFF -> new bookings work immediately again!
        off_res = self.client.post("/api/admin/maintenance", json={"enabled": False, "send_push": True})
        self.assertEqual(off_res.status_code, 200)
        self.assertFalse(off_res.get_json()["maintenance"]["enabled"])
        self.assertTrue(off_res.get_json()["push_dispatched"])

        resumed = self.client.post(
            "/api/bookings",
            json={
                "service_type": "pahatud",
                "customer_name": "Resumed Passenger",
                "customer_phone": "09175550888",
                "pickup_address": "Balbagon Port",
                "dropoff_address": "Agoho",
            },
        )
        self.assertEqual(resumed.status_code, 201)


if __name__ == "__main__":
    unittest.main()