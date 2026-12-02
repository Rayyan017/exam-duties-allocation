from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import coordinator_required

from .forms import AvailabilityForm, StaffCreateForm, StaffUpdateForm
from .models import Availability, Staff


@coordinator_required
def staff_list(request):
    members = Staff.objects.select_related('user').annotate(
        unavailable_count=Count('unavailability')
    )
    return render(request, 'staff/staff_list.html', {'members': members})


@coordinator_required
def staff_create(request):
    if request.method == 'POST':
        form = StaffCreateForm(request.POST)
        if form.is_valid():
            member = form.save()
            messages.success(request, f'{member.full_name} was added.')
            return redirect('staff:detail', pk=member.pk)
    else:
        form = StaffCreateForm()
    return render(request, 'staff/staff_form.html', {'form': form, 'title': 'Add staff member'})


@coordinator_required
def staff_detail(request, pk):
    """Shows one staff member and handles adding an unavailability window."""
    member = get_object_or_404(Staff, pk=pk)
    if request.method == 'POST':
        form = AvailabilityForm(request.POST)
        if form.is_valid():
            window = form.save(commit=False)
            window.staff = member
            window.save()
            messages.success(request, 'Unavailability added.')
            return redirect('staff:detail', pk=member.pk)
    else:
        form = AvailabilityForm()
    return render(request, 'staff/staff_detail.html', {
        'member': member,
        'form': form,
        'windows': member.unavailability.all(),
    })


@coordinator_required
def staff_edit(request, pk):
    member = get_object_or_404(Staff, pk=pk)
    if request.method == 'POST':
        form = StaffUpdateForm(request.POST, instance=member)
        if form.is_valid():
            form.save()
            messages.success(request, f'{member.full_name} was updated.')
            return redirect('staff:detail', pk=member.pk)
    else:
        form = StaffUpdateForm(instance=member)
    return render(request, 'staff/staff_form.html', {
        'form': form,
        'title': f'Edit {member.full_name}',
    })


@coordinator_required
@require_POST
def staff_toggle_active(request, pk):
    member = get_object_or_404(Staff, pk=pk)
    member.is_active = not member.is_active
    member.save(update_fields=['is_active'])
    state = 'activated' if member.is_active else 'deactivated'
    messages.success(request, f'{member.full_name} was {state}.')
    return redirect('staff:detail', pk=member.pk)


@coordinator_required
@require_POST
def availability_delete(request, pk):
    window = get_object_or_404(Availability, pk=pk)
    staff_pk = window.staff_id
    window.delete()
    messages.success(request, 'Unavailability removed.')
    return redirect('staff:detail', pk=staff_pk)