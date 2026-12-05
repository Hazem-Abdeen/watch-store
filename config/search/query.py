import re

from haystack.inputs import AutoQuery
from haystack.query import SQ, SearchQuerySet


MAX_QUERY_LENGTH = 255


def search_tokens(value):
    """Keep word boundaries, but let BG.1-10450 match BG110450."""
    return re.sub(r'[^\w\s]|_', '', value.casefold()).split()


class StorefrontSearchQuerySet(SearchQuerySet):
    def auto_query(self, query_string, fieldname='content'):
        # Preserve Oscar/Haystack's quoted phrases and negative terms.
        if (fieldname != 'content' or not 2 <= len(query_string) <= MAX_QUERY_LENGTH
                or '"' in query_string or any(word.startswith('-') for word in query_string.split())):
            return super().auto_query(query_string, fieldname)

        partial = SQ()
        for token in search_tokens(query_string):
            partial &= SQ(product_terms=token)
        if not partial:
            return super().auto_query(query_string, fieldname)
        return self.filter_and(SQ(content=AutoQuery(query_string)) | partial)
