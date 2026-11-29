from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from . import models

admin.site.register(models.Organization)
admin.site.register(models.Membership)
admin.site.register(models.Subscription)
admin.site.register(models.AuditLog)
admin.site.register(models.UsageRecord)


@admin.register(models.User)
class CustomUserAdmin(UserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "is_staff")
    fieldsets = UserAdmin.fieldsets
    add_fieldsets = ((None, {"fields": ("email", "password1", "password2")}),)
