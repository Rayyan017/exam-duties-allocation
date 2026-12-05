from django import forms

from config.forms import BootstrapFormMixin

from .models import ExamRoomRequirement, ExamSession, Room


class RoomForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Room
        fields = ['name', 'capacity']


class ExamSessionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ExamSession
        fields = ['course_name', 'exam_date', 'start_time', 'end_time', 'details']
        widgets = {
            'exam_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'start_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'end_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'details': forms.Textarea(attrs={'rows': 3}),
        }


class RequirementForm(BootstrapFormMixin, forms.ModelForm):
    """Adds a room (with its invigilator count) to one examination."""

    class Meta:
        model = ExamRoomRequirement
        fields = ['room', 'required_invigilators']

    def __init__(self, *args, session, **kwargs):
        super().__init__(*args, **kwargs)
        self.session = session

    def clean_room(self):
        room = self.cleaned_data['room']
        # The session is not a form field, so Django skips the unique check:
        # we do it here to give a clear message.
        if ExamRoomRequirement.objects.filter(session=self.session, room=room).exists():
            raise forms.ValidationError('This room is already added to this examination.')
        return room


class RequirementUpdateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ExamRoomRequirement
        fields = ['required_invigilators']