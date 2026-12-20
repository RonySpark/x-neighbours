#!/usr/bin/env python3
"""referenced_ids accepts hyphenated and variant reference type names.

Every handle, name, and id in here is fictional. Nothing is a real X account.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import x_neighbours as xn


def post_with(*refs, field="referenced_tweets"):
    return {field: [{"type": kind, "id": pid} for kind, pid in refs]}


class ReferencedIdsNormalizationTest(unittest.TestCase):
    def test_standard_replied_to_quoted_and_retweeted(self):
        post = post_with(
            ("replied_to", "101"),
            ("quoted", "102"),
            ("retweeted", "103"),
        )
        self.assertEqual(xn.referenced_ids(post, "replied_to"), ["101"])
        self.assertEqual(xn.referenced_ids(post, "quoted"), ["102"])
        self.assertEqual(xn.referenced_ids(post, "retweeted"), ["103"])

    def test_hyphenated_replied_to_matches_replied_to(self):
        post = post_with(("replied-to", "201"))
        self.assertEqual(xn.referenced_ids(post, "replied_to"), ["201"])
        self.assertEqual(xn.referenced_ids(post, "replied-to"), ["201"])

    def test_quote_matches_quoted(self):
        post = post_with(("quote", "301"))
        self.assertEqual(xn.referenced_ids(post, "quoted"), ["301"])
        self.assertEqual(xn.referenced_ids(post, "quote"), ["301"])

    def test_standard_quoted_still_matches_when_asked_as_quote(self):
        post = post_with(("quoted", "302"))
        self.assertEqual(xn.referenced_ids(post, "quoted"), ["302"])
        self.assertEqual(xn.referenced_ids(post, "quote"), ["302"])

    def test_case_and_hyphen_variants(self):
        reply = post_with(("REPLIED-TO", "401"))
        quote = post_with(("Quote", "402"))
        self.assertEqual(xn.referenced_ids(reply, "replied_to"), ["401"])
        self.assertEqual(xn.referenced_ids(quote, "quoted"), ["402"])

    def test_referenced_posts_fallback_uses_the_same_aliases(self):
        reply = post_with(("replied-to", "501"), field="referenced_posts")
        quote = post_with(("quote", "502"), field="referenced_posts")
        self.assertEqual(xn.referenced_ids(reply, "replied_to"), ["501"])
        self.assertEqual(xn.referenced_ids(quote, "quoted"), ["502"])

    def test_unknown_types_keep_their_own_ids(self):
        post = post_with(
            ("replied_to", "601"),
            ("quoted", "602"),
            ("retweeted", "603"),
            ("annotated", "604"),
            ("something-else", "605"),
        )
        self.assertEqual(xn.referenced_ids(post, "annotated"), ["604"])
        self.assertEqual(xn.referenced_ids(post, "something-else"), ["605"])
        self.assertEqual(xn.referenced_ids(post, "replied_to"), ["601"])
        self.assertEqual(xn.referenced_ids(post, "quoted"), ["602"])
        self.assertEqual(xn.referenced_ids(post, "retweeted"), ["603"])
        self.assertEqual(xn.referenced_ids(post, "missing"), [])

    def test_missing_id_is_skipped_for_variant_types(self):
        post = {
            "referenced_tweets": [
                {"type": "replied-to"},
                {"type": "quote", "id": "701"},
            ]
        }
        self.assertEqual(xn.referenced_ids(post, "replied_to"), [])
        self.assertEqual(xn.referenced_ids(post, "quoted"), ["701"])

    def test_direct_reply_parent_reads_hyphenated_replied_to(self):
        post = post_with(("replied-to", "801"))
        self.assertEqual(xn.direct_reply_parent(post), "801")


if __name__ == "__main__":
    unittest.main()
