import base64
import json
import unittest

try:
	from erpnext.erpnext_integrations.payment_gateways import webhooks as wh
except ImportError:  # esecuzione standalone senza Frappe
	import webhooks as wh

BODY = b'{"id":"evt_1","type":"payment_intent.succeeded"}'
SECRET = "whsec_test"


class TestStripe(unittest.TestCase):
	def test_valid(self):
		h = wh.stripe_sign(BODY, SECRET, 1_700_000_000)
		self.assertEqual(wh.verify_stripe(BODY, h, SECRET, now=1_700_000_100), 1_700_000_000)

	def test_rotation_accepts_any_v1(self):
		good = wh.stripe_sign(BODY, SECRET, 1_700_000_000)
		h = good + ",v1=" + "0" * 64 + ",v0=abc"
		wh.verify_stripe(BODY, h, SECRET, now=1_700_000_001)

	def test_rejects(self):
		h = wh.stripe_sign(BODY, SECRET, 1_700_000_000)
		cases = {
			"tampered body": (BODY + b" ", h, SECRET, 1_700_000_010),
			"wrong secret": (BODY, h, "whsec_other", 1_700_000_010),
			"replay": (BODY, h, SECRET, 1_700_000_000 + 301),
			"future": (BODY, h, SECRET, 1_700_000_000 - 301),
			"missing": (BODY, None, SECRET, 1_700_000_010),
			"no secret": (BODY, h, "", 1_700_000_010),
			"garbage": (BODY, "nonsense", SECRET, 1_700_000_010),
			"two timestamps": (BODY, "t=1,t=2,v1=aa", SECRET, 1),
			"letters in t": (BODY, "t=abc,v1=aa", SECRET, 1),
		}
		for name, (b, header, sec, now) in cases.items():
			with self.subTest(name), self.assertRaises(wh.SignatureError):
				wh.verify_stripe(b, header, sec, now=now)


def _keypair():
	from cryptography.hazmat.primitives import serialization
	from cryptography.hazmat.primitives.asymmetric import rsa

	key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
	return key, pem


class TestPayPal(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.key, cls.pem = _keypair()

	def headers(self, body, ts="2025-03-01T10:00:00Z", tid="T-1", wid="WH-1", url="https://api.paypal.com/v1/notifications/certs/CERT-1", key=None):
		from cryptography.hazmat.primitives import hashes
		from cryptography.hazmat.primitives.asymmetric import padding

		sig = base64.b64encode((key or self.key).sign(wh.paypal_message(tid, ts, wid, body), padding.PKCS1v15(), hashes.SHA256())).decode()
		return {"PAYPAL-TRANSMISSION-ID": tid, "PAYPAL-TRANSMISSION-TIME": ts, "PAYPAL-TRANSMISSION-SIG": sig, "PAYPAL-AUTH-ALGO": "SHA256withRSA", "PAYPAL-CERT-URL": url}

	NOW = 1740823200.0  # 2025-03-01T10:00:00Z

	def test_valid(self):
		self.assertTrue(wh.verify_paypal(BODY, self.headers(BODY), "WH-1", self.pem, now=self.NOW + 5))

	def test_message_format(self):
		self.assertEqual(wh.paypal_message("a", "b", "c", b""), b"a|b|c|0")

	def test_rejects(self):
		_, other_pem = _keypair()
		good = self.headers(BODY)
		bad_alg = dict(good, **{"PAYPAL-AUTH-ALGO": "SHA1withRSA"})
		missing = {k: v for k, v in good.items() if k != "PAYPAL-TRANSMISSION-SIG"}
		cases = {
			"tampered": (BODY + b"x", good, "WH-1", self.pem),
			"wrong webhook": (BODY, good, "WH-2", self.pem),
			"wrong key": (BODY, good, "WH-1", other_pem),
			"alg": (BODY, bad_alg, "WH-1", self.pem),
			"missing": (BODY, missing, "WH-1", self.pem),
			"evil cert host": (BODY, self.headers(BODY, url="https://evil.example/v1/notifications/certs/C"), "WH-1", self.pem),
			"http cert": (BODY, self.headers(BODY, url="http://api.paypal.com/v1/notifications/certs/C"), "WH-1", self.pem),
			"lookalike host": (BODY, self.headers(BODY, url="https://api.paypal.com.evil.io/v1/notifications/certs/C"), "WH-1", self.pem),
			"userinfo": (BODY, self.headers(BODY, url="https://api.paypal.com@evil.io/v1/notifications/certs/C"), "WH-1", self.pem),
			"bad path": (BODY, self.headers(BODY, url="https://api.paypal.com/other"), "WH-1", self.pem),
			"bad sig b64": (BODY, dict(good, **{"PAYPAL-TRANSMISSION-SIG": "!!!"}), "WH-1", self.pem),
		}
		for name, (b, h, wid, pem) in cases.items():
			with self.subTest(name), self.assertRaises(wh.SignatureError):
				wh.verify_paypal(b, h, wid, pem, now=self.NOW)

	def test_too_old(self):
		with self.assertRaises(wh.SignatureError):
			wh.verify_paypal(BODY, self.headers(BODY), "WH-1", self.pem, now=self.NOW + 7200)

	def test_case_insensitive_headers(self):
		h = {k.lower(): v for k, v in self.headers(BODY).items()}
		self.assertTrue(wh.verify_paypal(BODY, h, "WH-1", self.pem, now=self.NOW))


class TestSumUp(unittest.TestCase):
	EV = {"event_type": "checkout.status.updated", "payload": {"checkout_id": "88fcf8de-304d-4820-8f1c-ec880290eb92"}}

	def test_confirmed_by_api(self):
		co = {"id": "88fcf8de-304d-4820-8f1c-ec880290eb92", "status": "PAID", "merchant_code": "MABC1234"}
		self.assertEqual(wh.sumup_confirm(self.EV, lambda i: co, "MABC1234"), co)

	def test_rejects(self):
		good = {"id": "88fcf8de-304d-4820-8f1c-ec880290eb92", "merchant_code": "MABC1234"}
		for name, ev, fetch in (
			("other event", {"event_type": "x", "payload": {}}, lambda i: good),
			("bad id", {"event_type": "checkout.status.updated", "payload": {"checkout_id": "../x"}}, lambda i: good),
			("mismatch", self.EV, lambda i: dict(good, id="zzzzzzzz-1")),
			("other merchant", self.EV, lambda i: dict(good, merchant_code="MOTHER")),
			("not a dict", self.EV, lambda i: None),
		):
			with self.subTest(name), self.assertRaises(wh.SignatureError):
				wh.sumup_confirm(ev, fetch, "MABC1234")


if __name__ == "__main__":
	unittest.main()
