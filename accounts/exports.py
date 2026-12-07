import csv

from django.http import HttpResponse


def _safe(value):
    """Stop spreadsheet programs from running text that starts like a formula."""
    text = str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


def roster_csv_response(roster, rows):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = (
        f'attachment; filename="duty-roster-v{roster.version_number}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(['Version', 'Status', 'Date', 'Start', 'End', 'Course', 'Room', 'Staff'])
    for row in rows:
        base = [
            roster.version_number, roster.get_status_display(),
            row['exam_date'].isoformat(),
            row['start_time'].strftime('%H:%M'), row['end_time'].strftime('%H:%M'),
            _safe(row['course_name']), _safe(row['room_name']),
        ]
        for name in row['staff']:
            writer.writerow(base + [_safe(name)])
        for _ in range(row['missing']):
            writer.writerow(base + ['VACANT'])
    return response