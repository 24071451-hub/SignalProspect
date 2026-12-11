from django.db import models


class ResearchRun(models.Model):
    product = models.TextField()
    target = models.TextField()
    limit = models.PositiveIntegerField()
    baseline = models.JSONField(null=True)
    refinement = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Research run {self.pk}"
