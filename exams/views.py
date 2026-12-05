from django.contrib import messages
from django.db.models import Count, Sum
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import coordinator_required

from .forms import ExamSessionForm, RequirementForm, RequirementUpdateForm, RoomForm
from .models import ExamRoomRequirement, ExamSession, Room


# ---------- Rooms ----------

@coordinator_required
def room_list(request):
    """Lists rooms and handles adding a new one on the same page."""
    if request.method == 'POST':
        form = RoomForm(request.POST)
        if form.is_valid():
            room = form.save()
            messages.success(request, f'Room {room.name} was added.')
            return redirect('exams:room_list')
    else:
        form = RoomForm()
    rooms = Room.objects.annotate(exam_count=Count('requirements'))
    return render(request, 'exams/room_list.html', {'rooms': rooms, 'form': form})


@coordinator_required
def room_edit(request, pk):
    room = get_object_or_404(Room, pk=pk)
    if request.method == 'POST':
        form = RoomForm(request.POST, instance=room)
        if form.is_valid():
            form.save()
            messages.success(request, f'Room {room.name} was updated.')
            return redirect('exams:room_list')
    else:
        form = RoomForm(instance=room)
    return render(request, 'exams/exam_form.html', {
        'form': form,
        'title': f'Edit room {room.name}',
        'cancel_url': 'exams:room_list',
    })


@coordinator_required
@require_POST
def room_delete(request, pk):
    room = get_object_or_404(Room, pk=pk)
    try:
        room.delete()
    except ProtectedError:
        messages.error(request, f'Room {room.name} is used by an examination and cannot be deleted.')
    else:
        messages.success(request, f'Room {room.name} was deleted.')
    return redirect('exams:room_list')


# ---------- Examination sessions ----------

@coordinator_required
def exam_list(request):
    exams = ExamSession.objects.annotate(
        room_count=Count('requirements'),
        total_required=Sum('requirements__required_invigilators'),
    )
    return render(request, 'exams/exam_list.html', {'exams': exams})


@coordinator_required
def exam_create(request):
    if request.method == 'POST':
        form = ExamSessionForm(request.POST)
        if form.is_valid():
            exam = form.save()
            messages.success(request, f'{exam.course_name} was added. Now add its rooms.')
            return redirect('exams:exam_detail', pk=exam.pk)
    else:
        form = ExamSessionForm()
    return render(request, 'exams/exam_form.html', {
        'form': form,
        'title': 'Add examination',
        'cancel_url': 'exams:exam_list',
    })


@coordinator_required
def exam_detail(request, pk):
    """Shows one examination and handles adding a room requirement."""
    exam = get_object_or_404(ExamSession, pk=pk)
    if request.method == 'POST':
        form = RequirementForm(request.POST, session=exam)
        if form.is_valid():
            requirement = form.save(commit=False)
            requirement.session = exam
            requirement.save()
            messages.success(request, 'Room added to the examination.')
            return redirect('exams:exam_detail', pk=exam.pk)
    else:
        form = RequirementForm(session=exam)
    requirements = exam.requirements.select_related('room')
    total_required = sum(r.required_invigilators for r in requirements)
    return render(request, 'exams/exam_detail.html', {
        'exam': exam,
        'form': form,
        'requirements': requirements,
        'total_required': total_required,
        'has_rooms': Room.objects.exists(),
    })


@coordinator_required
def exam_edit(request, pk):
    exam = get_object_or_404(ExamSession, pk=pk)
    if request.method == 'POST':
        form = ExamSessionForm(request.POST, instance=exam)
        if form.is_valid():
            form.save()
            messages.success(request, f'{exam.course_name} was updated.')
            return redirect('exams:exam_detail', pk=exam.pk)
    else:
        form = ExamSessionForm(instance=exam)
    return render(request, 'exams/exam_form.html', {
        'form': form,
        'title': f'Edit {exam.course_name}',
        'cancel_url': 'exams:exam_list',
    })


@coordinator_required
@require_POST
def exam_delete(request, pk):
    exam = get_object_or_404(ExamSession, pk=pk)
    try:
        exam.delete()
    except ProtectedError:
        # Will apply once duties are allocated (Phase 5 onwards).
        messages.error(request, f'{exam.course_name} has allocated duties and cannot be deleted.')
        return redirect('exams:exam_detail', pk=pk)
    messages.success(request, f'{exam.course_name} was deleted.')
    return redirect('exams:exam_list')


# ---------- Room requirements ----------

@coordinator_required
def requirement_edit(request, pk):
    requirement = get_object_or_404(ExamRoomRequirement, pk=pk)
    if request.method == 'POST':
        form = RequirementUpdateForm(request.POST, instance=requirement)
        if form.is_valid():
            form.save()
            messages.success(request, 'Required invigilators updated.')
            return redirect('exams:exam_detail', pk=requirement.session_id)
    else:
        form = RequirementUpdateForm(instance=requirement)
    return render(request, 'exams/exam_form.html', {
        'form': form,
        'title': f'Invigilators for {requirement.room.name}',
        'cancel_url': 'exams:exam_list',
    })


@coordinator_required
@require_POST
def requirement_delete(request, pk):
    requirement = get_object_or_404(ExamRoomRequirement, pk=pk)
    session_pk = requirement.session_id
    try:
        requirement.delete()
    except ProtectedError:
        messages.error(request, 'This room has allocated duties and cannot be removed.')
    else:
        messages.success(request, 'Room removed from the examination.')
    return redirect('exams:exam_detail', pk=session_pk)