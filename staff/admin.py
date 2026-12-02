from django.contrib import admin

from .models import Availability, Staff


@admin.register(Staff)
class StaffAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'department', 'max_duties', 'max_duties_per_day', 'is_active')
    list_filter = ('is_active', 'department')
    search_fields = ('full_name', 'user__username')


@admin.register(Availability)
class AvailabilityAdmin(admin.ModelAdmin):
    list_display = ('staff', 'date', 'start_time', 'end_time')
    list_filter = ('date',)