from rest_framework import viewsets

from trends.models import Trend, TrendCandidate

from .serializers import TrendCandidateSerializer, TrendSerializer


# API ViewSets (лише staff — див. REST_FRAMEWORK у settings).
# Моделі трендів поки лишаються: їх видалення потребує міграції.
class TrendViewSet(viewsets.ModelViewSet):
    queryset = Trend.objects.all()
    serializer_class = TrendSerializer


class TrendCandidateViewSet(viewsets.ModelViewSet):
    queryset = TrendCandidate.objects.all()
    serializer_class = TrendCandidateSerializer
