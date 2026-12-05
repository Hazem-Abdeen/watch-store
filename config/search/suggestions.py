from django.db import transaction
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .facets import base_sqs
from .query import MAX_QUERY_LENGTH, search_tokens


@transaction.non_atomic_requests
@require_GET
@never_cache
def product_suggestions(request):
    query = request.GET.get('q', '').strip()
    matches = []
    if 2 <= len(query) <= MAX_QUERY_LENGTH and search_tokens(query):
        matches = base_sqs(with_facets=False).auto_query(query).load_all()[:6]
    return render(request, 'oscar/partials/search/suggestions.html', {'matches': matches})
