from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import coordinator_required
from staff.models import Staff

from .exports import roster_csv_response
from .forms import StaffChoiceForm
from .models import Allocation, Roster, Vacancy
from .services import (
    AllocationError, RosterError, build_roster_rows, create_revision, current_roster,
    discard_draft, fill_vacancy, generate_draft_roster, latest_published_roster,
    publish_roster, replace_staff, roster_groups, roster_totals, workload_summary,
)

VIEW_TABS = [('room', 'By room'), ('date', 'By date'), ('staff', 'By staff')]
AUDIT_LOG_LIMIT = 100  # how many change-history rows the roster page shows

@coordinator_required
def dashboard(request):
    roster = current_roster()
    context = {'roster': roster}
    if roster:
        allocated, unfilled = roster_totals(roster)
        context.update(
            rows=build_roster_rows(roster),
            workload=workload_summary(roster),
            allocated=allocated,
            unfilled=unfilled,
        )
    return render(request, 'allocation/dashboard.html', context)


@coordinator_required
@require_POST
def generate(request):
    try:
        roster = generate_draft_roster(request.user)
    except AllocationError as error:
        messages.error(request, str(error))
    else:
        allocated, unfilled = roster_totals(roster)
        if unfilled:
            messages.warning(
                request,
                f'Draft v{roster.version_number} generated: {allocated} duty assignment(s) made, '
                f'but {unfilled} position(s) could not be filled. '
                f'See the unfilled duties below.',
            )
        else:
            messages.success(
                request,
                f'Draft v{roster.version_number} generated: all {allocated} required '
                f'positions were filled.',
            )
    return redirect('allocation:dashboard')


@coordinator_required
@require_POST
def discard(request):
    if discard_draft():
        messages.success(request, 'The draft roster was discarded.')
    else:
        messages.info(request, 'There is no draft roster to discard.')
    return redirect('allocation:dashboard')


# ---------- roster versions ----------

@coordinator_required
def roster_list(request):
    rosters = list(Roster.objects.select_related('created_by', 'based_on'))
    for roster in rosters:
        roster.allocated, roster.unfilled = roster_totals(roster)
    return render(request, 'allocation/roster_list.html', {'rosters': rosters})


@coordinator_required
def roster_detail(request, pk):
    roster = get_object_or_404(Roster, pk=pk)
    by = request.GET.get('by', 'room')
    if by not in ('room', 'date', 'staff'):
        by = 'room'
    allocated, unfilled = roster_totals(roster)
    is_draft = roster.status == Roster.DRAFT

    context = {
        'roster': roster,
        'by': by,
        'tabs': VIEW_TABS,
        'groups': roster_groups(roster, by),
        'allocated': allocated,
        'unfilled': unfilled,
        'workload': workload_summary(roster),
        'audit_logs': roster.audit_logs.select_related('user', 'previous_staff', 'new_staff')[:AUDIT_LOG_LIMIT],
        'is_draft': is_draft,
    }
    if is_draft:
        context.update(
            allocations=roster.allocations.select_related('staff'),
            vacancies=roster.vacancies.all(),
            staff_choices=Staff.objects.filter(is_active=True),
        )
    else:
        latest = latest_published_roster()
        context['can_revise'] = (
            latest is not None and latest.pk == roster.pk
            and not Roster.objects.filter(status=Roster.DRAFT).exists()
        )
    return render(request, 'allocation/roster_detail.html', context)


@coordinator_required
@require_POST
def roster_publish(request, pk):
    roster = get_object_or_404(Roster, pk=pk)
    try:
        publish_roster(roster, request.user)
    except RosterError as error:
        messages.error(request, str(error))
    else:
        _, unfilled = roster_totals(roster)
        if unfilled:
            messages.warning(
                request,
                f'Version {roster.version_number} was published with {unfilled} vacant '
                f'position(s), which stay visible.',
            )
        else:
            messages.success(request, f'Version {roster.version_number} was published.')
    return redirect('allocation:roster_detail', pk=roster.pk)


@coordinator_required
@require_POST
def revise(request):
    try:
        draft = create_revision(request.user)
    except RosterError as error:
        messages.error(request, str(error))
        return redirect('allocation:roster_list')
    messages.success(
        request,
        f'Version {draft.version_number} was created as an editable draft. '
        f'The published version is unchanged.',
    )
    return redirect('allocation:roster_detail', pk=draft.pk)


# ---------- editing a draft ----------

def _chosen_staff(request, error_message):
    """The staff member picked in a replace or fill form, or None (an error is queued)."""
    form = StaffChoiceForm(request.POST)
    if not form.is_valid():
        messages.error(request, error_message)
        return None
    return form.cleaned_data['staff']


@coordinator_required
@require_POST
def replace(request, pk):
    allocation = get_object_or_404(Allocation.objects.select_related('roster', 'staff'), pk=pk)
    new_staff = _chosen_staff(request, 'Choose a staff member to replace with.')
    if new_staff is not None:
        previous = allocation.staff
        try:
            replace_staff(allocation, new_staff, request.user)
        except RosterError as error:
            messages.error(request, str(error))
        else:
            messages.success(
                request,
                f'{allocation.course_name} ({allocation.room_name}): '
                f'{previous.full_name} replaced by {new_staff.full_name}.',
            )
    return redirect('allocation:roster_detail', pk=allocation.roster_id)


@coordinator_required
@require_POST
def fill(request, pk):
    vacancy = get_object_or_404(Vacancy.objects.select_related('roster'), pk=pk)
    roster_pk = vacancy.roster_id
    staff = _chosen_staff(request, 'Choose a staff member to assign.')
    if staff is not None:
        try:
            fill_vacancy(vacancy, staff, request.user)
        except RosterError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f'{staff.full_name} was assigned to the vacant position.')
    return redirect('allocation:roster_detail', pk=roster_pk)

@coordinator_required
def roster_export(request, pk):
    roster = get_object_or_404(Roster, pk=pk)
    return roster_csv_response(roster, build_roster_rows(roster))


@coordinator_required
def roster_print(request, pk):
    roster = get_object_or_404(Roster, pk=pk)
    allocated, unfilled = roster_totals(roster)
    return render(request, 'allocation/roster_print.html', {
        'roster': roster,
        'rows': build_roster_rows(roster),
        'staff_groups': roster_groups(roster, 'staff'),
        'allocated': allocated,
        'unfilled': unfilled,
    })