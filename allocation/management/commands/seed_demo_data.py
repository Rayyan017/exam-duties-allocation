from datetime import date, time, timedelta
from time import perf_counter

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import UserProfile
from allocation.models import Roster
from allocation.services import generate_draft_roster
from exams.models import ExamRoomRequirement, ExamSession, Room
from staff.models import Availability, Staff

User = get_user_model()
DEMO_PASSWORD = 'Demo-pass-12345'
DEMO_DAY = date(2026, 12, 21)


class Command(BaseCommand):
    help = (
        'Loads demo data (--size demo) or a performance data set (--size perf). '
        'WARNING: --reset deletes all existing staff, rooms, examinations and rosters.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--size', choices=['demo', 'perf'], default='demo')
        parser.add_argument('--reset', action='store_true',
                            help='Delete existing staff, rooms, examinations and rosters first.')
        parser.add_argument('--generate', action='store_true',
                            help='Generate a draft roster afterwards and time it.')

    def handle(self, *args, **options):
        if options['reset']:
            self._reset()
        elif Staff.objects.exists() or ExamSession.objects.exists() or Room.objects.exists():
            raise CommandError('Data already exists. Use --reset to wipe it first.')

        # Hash the demo password once; hashing 100 times would be very slow.
        self.password_hash = make_password(DEMO_PASSWORD)
        with transaction.atomic():
            if options['size'] == 'perf':
                self._seed_perf()
            else:
                self._seed_demo()

        self.stdout.write(self.style.SUCCESS(
            f'Loaded {Staff.objects.count()} staff, {Room.objects.count()} rooms, '
            f'{ExamSession.objects.count()} examinations, '
            f'{ExamRoomRequirement.objects.count()} room requirements.'
        ))
        self.stdout.write(f'Staff login password: {DEMO_PASSWORD}')
        if options['generate']:
            self._generate()

    def _reset(self):
        with transaction.atomic():
            Roster.objects.all().delete()          # also removes allocations and vacancies
            ExamSession.objects.all().delete()     # also removes room requirements
            Room.objects.all().delete()
            User.objects.filter(staff_member__isnull=False).delete()  # staff logins

    def _staff(self, username, full_name, max_duties, max_per_day=None):
        user = User.objects.create(username=username, password=self.password_hash)
        return Staff.objects.create(
            user=user, full_name=full_name, department='Software Engineering',
            max_duties=max_duties, max_duties_per_day=max_per_day,
        )

    def _exam(self, course, day, start, end, rooms):
        exam = ExamSession.objects.create(
            course_name=course, exam_date=day, start_time=start, end_time=end,
        )
        for room, required in rooms:
            ExamRoomRequirement.objects.create(
                session=exam, room=room, required_invigilators=required,
            )

    def _seed_demo(self):
        self._staff('demo_ali', 'Ali', 3)
        self._staff('demo_bilal', 'Bilal', 3)
        hina = self._staff('demo_hina', 'Hina', 3)
        self._staff('demo_sana', 'Sana', 1)      # only one duty allowed
        self._staff('demo_zara', 'Zara', 3)
        Availability.objects.create(
            staff=hina, date=DEMO_DAY, start_time=time(8, 0), end_time=time(10, 0),
            reason='Meeting',
        )
        r101 = Room.objects.create(name='Room 101', capacity=40)
        r102 = Room.objects.create(name='Room 102', capacity=30)
        r103 = Room.objects.create(name='Room 103', capacity=50)
        self._exam('Software Construction', DEMO_DAY, time(9, 0), time(12, 0),
                   [(r101, 2), (r102, 1)])
        # Starts at 11:00, so it partially overlaps the exam above.
        self._exam('Database Systems', DEMO_DAY, time(11, 0), time(13, 0), [(r103, 3)])
        self._exam('Operating Systems', DEMO_DAY + timedelta(days=1),
                   time(9, 0), time(11, 0), [(r101, 2)])

    def _seed_perf(self):
        for number in range(1, 101):
            self._staff(f'demo_staff_{number:03d}', f'Staff {number:03d}', 5)
        rooms = [Room.objects.create(name=f'Room {n:02d}', capacity=40) for n in range(1, 11)]
        times = [
            (time(9, 0), time(12, 0)), (time(10, 0), time(13, 0)),
            (time(13, 0), time(15, 0)), (time(14, 0), time(16, 0)),
        ]
        for index in range(20):
            day = DEMO_DAY + timedelta(days=index // 4)
            start, end = times[index % 4]
            room_count = 3 if index % 2 == 0 else 2   # 10 x 3 + 10 x 2 = 50 requirements
            self._exam(f'Course {index + 1:02d}', day, start, end,
                       [(room, 2) for room in rooms[:room_count]])

    def _generate(self):
        coordinator = User.objects.filter(profile__role=UserProfile.COORDINATOR).first()
        if coordinator is None:
            raise CommandError('Create a coordinator first: python manage.py createsuperuser')
        started = perf_counter()
        roster = generate_draft_roster(coordinator)
        elapsed = perf_counter() - started
        assigned = roster.allocations.count()
        vacant = sum(v.missing_count for v in roster.vacancies.all())
        self.stdout.write(self.style.SUCCESS(
            f'Draft v{roster.version_number}: {assigned} duties assigned, '
            f'{vacant} vacant, generated in {elapsed:.3f} seconds.'
        ))