from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import coordinator_required

from .services import (
    AllocationError, build_roster_rows, current_roster, discard_draft,
    generate_draft_roster, roster_totals, workload_summary,
)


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