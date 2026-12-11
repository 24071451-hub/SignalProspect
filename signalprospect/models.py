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


class ProspectList(models.Model):
    name = models.CharField(max_length=200, unique=True)
    product = models.TextField()
    target = models.TextField()
    timezone = models.CharField(max_length=100, default="Asia/Kuala_Lumpur")
    weekday = models.PositiveSmallIntegerField(default=0)
    hour = models.PositiveSmallIntegerField(default=9)
    next_due = models.DateTimeField()
    last_success = models.DateTimeField(null=True, blank=True)
    simulation = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.name


class ListUpdate(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running"
        SUCCEEDED = "succeeded"
        FAILED = "failed"

    prospect_list = models.ForeignKey(ProspectList, on_delete=models.CASCADE, related_name="updates")
    scheduled_slot = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status, default=Status.RUNNING)
    reason = models.TextField(blank=True)
    summary = models.JSONField(default=dict, blank=True)
    attempt = models.PositiveIntegerField(default=1)
    claimed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prospect_list", "scheduled_slot"], name="list_update_slot_unique")
        ]


class ListCompany(models.Model):
    prospect_list = models.ForeignKey(ProspectList, on_delete=models.CASCADE, related_name="companies")
    identity = models.TextField()
    name = models.TextField()
    website = models.URLField(max_length=2000, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prospect_list", "identity"], name="list_company_identity_unique")
        ]


class ListMember(models.Model):
    prospect_list = models.ForeignKey(ProspectList, on_delete=models.CASCADE, related_name="members")
    employer = models.ForeignKey(ListCompany, on_delete=models.SET_NULL, null=True, related_name="members")
    identity = models.TextField()
    observation = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prospect_list", "identity"], name="list_member_identity_unique")
        ]


class ListProject(models.Model):
    prospect_list = models.ForeignKey(ProspectList, on_delete=models.CASCADE, related_name="projects")
    company = models.ForeignKey(ListCompany, on_delete=models.SET_NULL, null=True, related_name="projects")
    identity = models.TextField()
    observation = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prospect_list", "identity"], name="list_project_identity_unique")
        ]


class ProjectRelation(models.Model):
    project = models.ForeignKey(ListProject, on_delete=models.CASCADE, related_name="relations")
    member = models.ForeignKey(ListMember, on_delete=models.CASCADE, related_name="project_relations")
    role = models.TextField()
    source_url = models.URLField(max_length=2000)
    claim = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "member", "role"], name="project_member_role_unique")
        ]
