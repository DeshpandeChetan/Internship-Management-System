#Internship-Management-System\apps\authentication\models.py
import uuid
import hashlib
from django.db import models
from django.contrib.auth.models import User
from .validators import validate_mobile_number
from apps.core.recycle import RecyclableModel

class UserProfile(RecyclableModel):
    ROLE_CHOICES = (
        ('admin', 'Admin'),
        ('evaluator', 'Faculty Evaluator'),
        ('student', 'Student'),
    )
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student', null=True, blank=True)
    department = models.ForeignKey('core.Department', on_delete=models.SET_NULL, null=True, blank=True, related_name='user_profiles')
    phone_number = models.CharField(max_length=20, blank=True, validators=[validate_mobile_number])
    is_active = models.BooleanField(default=True)  # User is active
    is_approved = models.BooleanField(default=False)  # Admin approval required for students
    created_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.user.email} - {self.get_role_display()}"
    
    def get_full_name(self):
        return self.user.get_full_name() or self.user.email
    
    def can_login(self):
        """Check if user can login (active and approved)"""
        if self.deleted_at or (self.role == 'student' and getattr(getattr(self.user, 'student_profile', None), 'deleted_at', None)):
            return False
        return self.is_active and self.is_approved and self.role in dict(self.ROLE_CHOICES)

    class Meta:
        base_manager_name = 'all_objects'
        default_manager_name = 'objects'
        constraints = [models.CheckConstraint(condition=models.Q(role__in=['student', 'evaluator', 'admin']) | models.Q(role__isnull=True), name='valid_ims_role')]

    @classmethod
    def pending_requests(cls):
        return cls.objects.filter(is_approved=False, is_active=True, user__is_active=True).exclude(
            user__student_profile__deleted_at__isnull=False,
        )


class BlockedLoginIdentity(models.Model):
    """Legacy deletion hashes, retained without enforcing login restrictions."""
    email_hash = models.CharField(max_length=64, unique=True)

    @staticmethod
    def key(email):
        return hashlib.sha256(email.strip().lower().encode('utf-8')).hexdigest()
