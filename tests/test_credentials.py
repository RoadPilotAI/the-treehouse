import os
import unittest
from unittest.mock import patch

from credentials import CredentialError, SessionOnlyStore, credential_store, encode_blob, decode_blob


class CredentialTests(unittest.TestCase):
    def test_blob_roundtrip_and_limits(self):
        self.assertEqual(decode_blob(encode_blob("fixture-key","fixture-model")),("fixture-key","fixture-model"))
        with self.assertRaises(CredentialError):
            encode_blob("x"*4000,"model")
        with self.assertRaises(CredentialError):
            decode_blob(b'{"key":42,"model":"m"}')

    @patch("credentials.os.name","posix")
    def test_no_plaintext_fallback(self):
        store=credential_store()
        self.assertIsInstance(store,SessionOnlyStore)
        self.assertFalse(store.available)
        with self.assertRaises(CredentialError):
            store.save("gem","fixture","model")
        self.assertIsNone(store.load("gem"))


if __name__=="__main__":
    unittest.main()
