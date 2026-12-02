import datetime

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from config.forms import BootstrapFormMixin

from .models import Availability, Staff

User = get_user_model()

STAFF_FIELDS = ['full_name', 'department', 'max_duties', 'max_duties_per_day', 'is_active']


class StaffCreateForm(BootstrapFormMixin, forms.ModelForm):
    """Creates the login account and the staff record in one step."""

    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput)

    field_order = ['username', 'password'] + STAFF_FIELDS

    class Meta:
        model = Staff
        fields = STAFF_FIELDS

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('A user with this username already exists.')
        return username

    def clean_password(self):
        password = self.cleaned_data['password']
        validate_password(password)  # Django's built-in strength rules
        return password

    def save(self, commit=True):
        # Both records are created together or not at all.
        with transaction.atomic():
            user = User.objects.create_user(
                username=self.cleaned_data['username'],
                password=self.cleaned_data['password'],
            )
            staff = super().save(commit=False)
            staff.user = user
            staff.save()
        return staff


class StaffUpdateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Staff
        fields = STAFF_FIELDS


class AvailabilityForm(BootstrapFormMixin, forms.ModelForm):
    all_day = forms.BooleanField(required=False, label='All day')

    class Meta:
        model = Availability
        fields = ['date', 'start_time', 'end_time', 'reason']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'start_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'end_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Times are optional only when "All day" is ticked (checked in clean()).
        self.fields['start_time'].required = False
        self.fields['end_time'].required = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('all_day'):
            cleaned['start_time'] = datetime.time(0, 0)
            cleaned['end_time'] = datetime.time(23, 59, 59)
        else:
            for name in ('start_time', 'end_time'):
                if not cleaned.get(name) and name not in self.errors:
                    self.add_error(name, 'Required unless "All day" is ticked.')
        return cleaned