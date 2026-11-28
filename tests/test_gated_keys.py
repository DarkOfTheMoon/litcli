"""The shared key normalizer's message tag: derived from the forms, or the site's prefix.

The tag is the ``[site]`` label and the prefix the normalizer strips. It used to be a required
argument every site passed; it is now read off the documented forms, with ``KEY_PREFIX`` as the
fallback, so a site whose forms name no ``site:`` shape still gets the label — even if its
``normalize_key`` override is ever dropped.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli.backends import acm, aiaa, aip, aps, cambridge, ieee, iop, sciencedirect, tandf
from litcli.backends._gated import _FORMS_TAG_RE, GatedBackend
from litcli.errors import BadInput

#: The sites whose documented forms carry a ``site:<DOI>`` shape; each must spell its own prefix.
PREFIXED = (acm, aip, aiaa, aps, cambridge, ieee, iop, tandf)

DOI = "10.1016/j.apm.2014.03.020"


def _backend(mod):
    return next(value for value in vars(mod).values()
                if isinstance(value, type) and value.__module__ == mod.__name__
                and value.__name__.endswith("Backend"))


class DerivedTagTest(unittest.TestCase):
    def test_the_forms_name_the_prefix(self):
        for mod in PREFIXED:
            backend = _backend(mod)
            with self.subTest(backend.__name__):
                found = _FORMS_TAG_RE.search(backend.KEY_FORMS)
                self.assertIsNotNone(found)
                self.assertEqual(found.group(1), backend.KEY_PREFIX)

    def test_both_messages_carry_the_tag(self):
        for mod in PREFIXED:
            name = _backend(mod).KEY_PREFIX
            with self.subTest(name):
                with self.assertRaises(BadInput) as empty:
                    mod.normalize_key(f"{name}:")
                self.assertEqual(str(empty.exception),
                                 f"[{name}] empty key (expected {_backend(mod).KEY_FORMS})")
                with self.assertRaises(BadInput) as junk:
                    mod.normalize_key("hello world")
                self.assertEqual(str(junk.exception),
                                 f"[{name}] not a DOI, {_backend(mod).KEY_FORMS}: 'hello world'")


class PrefixFallbackTest(unittest.TestCase):
    """ScienceDirect's forms ("a DOI, a PII or a ScienceDirect URL") name no ``site:`` shape."""

    def test_the_override_still_answers_today(self):
        self.assertEqual(sciencedirect.normalize_key(f"sciencedirect:{DOI}"), f"doi:{DOI}")

    def test_the_override_message_text_is_pinned(self):
        # The wording behind the override, by bytes: the forms-pinning test above cannot see it.
        with self.assertRaises(BadInput) as empty:
            sciencedirect.normalize_key("  ")
        self.assertEqual(str(empty.exception), "[sciencedirect] empty key")
        with self.assertRaises(BadInput) as junk:
            sciencedirect.normalize_key("hello world")
        self.assertEqual(str(junk.exception),
                         "[sciencedirect] not a DOI, PII or ScienceDirect URL: 'hello world'")

    def test_the_inherited_method_falls_back_to_the_prefix(self):
        # With the override gone the inherited method must still label the site, not answer
        # "[] empty key".
        with mock.patch.object(sciencedirect.ScienceDirectBackend, "normalize_key",
                               GatedBackend.normalize_key):
            backend = sciencedirect.ScienceDirectBackend()
            # ``doi_from`` strips ``[a-z]+:`` on its own, so this line would also hold without
            # the fallback; the empty key below is the guard.
            self.assertEqual(backend.normalize_key(f"sciencedirect:{DOI}"), f"doi:{DOI}")
            with self.assertRaises(BadInput) as ctx:
                backend.normalize_key("sciencedirect:")
        self.assertEqual(
            str(ctx.exception),
            f"[sciencedirect] empty key (expected {sciencedirect.ScienceDirectBackend.KEY_FORMS})")


if __name__ == "__main__":
    unittest.main()
