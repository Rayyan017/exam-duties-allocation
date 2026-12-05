from django.contrib import admin

from .models import ExamRoomRequirement, ExamSession, Room


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ('name', 'capacity')


class RequirementInline(admin.TabularInline):
    model = ExamRoomRequirement
    extra = 0


@admin.register(ExamSession)
class ExamSessionAdmin(admin.ModelAdmin):
    list_display = ('course_name', 'exam_date', 'start_time', 'end_time')
    list_filter = ('exam_date',)
    inlines = [RequirementInline]