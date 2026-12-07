from django import forms

from staff.models import Staff


class StaffChoiceForm(forms.Form):
    """Validates the staff member picked in a replace or fill form."""

    staff = forms.ModelChoiceField(queryset=Staff.objects.all())