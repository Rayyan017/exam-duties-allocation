from django.contrib import admin

from .models import Allocation, Roster, Vacancy

admin.site.register(Roster)
admin.site.register(Allocation)
admin.site.register(Vacancy)