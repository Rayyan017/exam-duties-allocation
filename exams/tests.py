from datetime import date, time

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserProfile

from .models import ExamRoomRequirement, ExamSession, Room

User = get_user_model()
PASSWORD = 'Test-pass-12345'


def make_coordinator():
    user = User.objects.create_user('coord', password=PASSWORD)
    user.profile.role = UserProfile.COORDINATOR
    user.profile.save()
    return user


def make_staff_user():
    return User.objects.create_user('sara', password=PASSWORD)


def make_room(name='Room 101', capacity=40):
    return Room.objects.create(name=name, capacity=capacity)


def make_exam(course='Software Construction', day=date(2026, 12, 21),
              start=time(9, 0), end=time(12, 0)):
    return ExamSession.objects.create(
        course_name=course, exam_date=day, start_time=start, end_time=end,
    )


def make_requirement(exam, room, required=2):
    return ExamRoomRequirement.objects.create(
        session=exam, room=room, required_invigilators=required,
    )


class ExamModelTests(TestCase):
    def test_end_must_be_after_start(self):
        exam = ExamSession(
            course_name='SC', exam_date=date(2026, 12, 21),
            start_time=time(12, 0), end_time=time(9, 0),
        )
        with self.assertRaises(ValidationError):
            exam.full_clean()

    def test_database_rejects_end_equal_to_start(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_exam(start=time(9, 0), end=time(9, 0))

    def test_duration_in_minutes_and_hours(self):
        exam = make_exam(start=time(9, 0), end=time(12, 30))
        self.assertEqual(exam.duration_minutes, 210)
        self.assertEqual(exam.duration_hours, 3.5)

    def test_zero_required_invigilators_is_invalid(self):
        requirement = ExamRoomRequirement(
            session=make_exam(), room=make_room(), required_invigilators=0,
        )
        with self.assertRaises(ValidationError):
            requirement.full_clean()

    def test_database_rejects_zero_required_invigilators(self):
        exam, room = make_exam(), make_room()
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_requirement(exam, room, required=0)

    def test_same_room_twice_in_one_exam_is_rejected_by_database(self):
        exam, room = make_exam(), make_room()
        make_requirement(exam, room)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_requirement(exam, room)

    def test_same_room_is_allowed_in_different_exams(self):
        room = make_room()
        make_requirement(make_exam(course='Course A'), room)
        make_requirement(make_exam(course='Course B'), room)
        self.assertEqual(room.requirements.count(), 2)

    def test_room_capacity_of_zero_is_invalid(self):
        room = Room(name='Hall', capacity=0)
        with self.assertRaises(ValidationError):
            room.full_clean()


class ExamAccessTests(TestCase):
    def test_anonymous_user_is_redirected_to_login(self):
        url = reverse('exams:exam_list')
        response = self.client.get(url)
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={url}")

    def test_staff_user_is_forbidden_everywhere(self):
        make_staff_user()
        exam, room = make_exam(), make_room()
        requirement = make_requirement(exam, room)
        self.client.login(username='sara', password=PASSWORD)
        urls = [
            reverse('exams:room_list'),
            reverse('exams:room_edit', args=[room.pk]),
            reverse('exams:room_delete', args=[room.pk]),
            reverse('exams:exam_list'),
            reverse('exams:exam_create'),
            reverse('exams:exam_detail', args=[exam.pk]),
            reverse('exams:exam_edit', args=[exam.pk]),
            reverse('exams:exam_delete', args=[exam.pk]),
            reverse('exams:requirement_edit', args=[requirement.pk]),
            reverse('exams:requirement_delete', args=[requirement.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)


class RoomTests(TestCase):
    def setUp(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)

    def test_add_room(self):
        response = self.client.post(
            reverse('exams:room_list'), {'name': 'Room 101', 'capacity': '40'}
        )
        self.assertRedirects(response, reverse('exams:room_list'))
        self.assertTrue(Room.objects.filter(name='Room 101', capacity=40).exists())

    def test_duplicate_room_name_is_rejected(self):
        make_room('Room 101')
        response = self.client.post(
            reverse('exams:room_list'), {'name': 'Room 101', 'capacity': '30'}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('name', response.context['form'].errors)
        self.assertEqual(Room.objects.count(), 1)

    def test_zero_capacity_is_rejected(self):
        response = self.client.post(
            reverse('exams:room_list'), {'name': 'Hall', 'capacity': '0'}
        )
        self.assertIn('capacity', response.context['form'].errors)
        self.assertEqual(Room.objects.count(), 0)

    def test_edit_room(self):
        room = make_room()
        self.client.post(
            reverse('exams:room_edit', args=[room.pk]),
            {'name': 'Room 101', 'capacity': '60'},
        )
        room.refresh_from_db()
        self.assertEqual(room.capacity, 60)

    def test_delete_unused_room(self):
        room = make_room()
        response = self.client.post(reverse('exams:room_delete', args=[room.pk]))
        self.assertRedirects(response, reverse('exams:room_list'))
        self.assertFalse(Room.objects.filter(pk=room.pk).exists())

    def test_delete_room_in_use_is_blocked(self):
        room = make_room()
        make_requirement(make_exam(), room)
        response = self.client.post(reverse('exams:room_delete', args=[room.pk]))
        self.assertRedirects(response, reverse('exams:room_list'))
        self.assertTrue(Room.objects.filter(pk=room.pk).exists())

    def test_room_delete_requires_post(self):
        room = make_room()
        response = self.client.get(reverse('exams:room_delete', args=[room.pk]))
        self.assertEqual(response.status_code, 405)


class ExamSessionTests(TestCase):
    def setUp(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)

    def exam_data(self, **overrides):
        data = {
            'course_name': 'Software Construction',
            'exam_date': '2026-12-21',
            'start_time': '09:00',
            'end_time': '12:00',
            'details': 'Midterm',
        }
        data.update(overrides)
        return data

    def test_create_exam(self):
        response = self.client.post(reverse('exams:exam_create'), self.exam_data())
        exam = ExamSession.objects.get()
        self.assertRedirects(response, reverse('exams:exam_detail', args=[exam.pk]))
        self.assertEqual(exam.start_time, time(9, 0))
        self.assertEqual(exam.end_time, time(12, 0))

    def test_end_before_start_is_rejected(self):
        response = self.client.post(
            reverse('exams:exam_create'),
            self.exam_data(start_time='12:00', end_time='09:00'),
        )
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(ExamSession.objects.count(), 0)

    def test_end_equal_to_start_is_rejected(self):
        response = self.client.post(
            reverse('exams:exam_create'),
            self.exam_data(start_time='09:00', end_time='09:00'),
        )
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(ExamSession.objects.count(), 0)

    def test_invalid_time_is_rejected(self):
        response = self.client.post(
            reverse('exams:exam_create'), self.exam_data(start_time='25:00')
        )
        self.assertIn('start_time', response.context['form'].errors)
        self.assertEqual(ExamSession.objects.count(), 0)

    def test_edit_exam(self):
        exam = make_exam()
        self.client.post(
            reverse('exams:exam_edit', args=[exam.pk]),
            self.exam_data(end_time='13:00'),
        )
        exam.refresh_from_db()
        self.assertEqual(exam.end_time, time(13, 0))

    def test_delete_exam_removes_its_requirements(self):
        exam, room = make_exam(), make_room()
        make_requirement(exam, room)
        response = self.client.post(reverse('exams:exam_delete', args=[exam.pk]))
        self.assertRedirects(response, reverse('exams:exam_list'))
        self.assertEqual(ExamSession.objects.count(), 0)
        self.assertEqual(ExamRoomRequirement.objects.count(), 0)

    def test_exam_list_shows_totals(self):
        exam = make_exam()
        make_requirement(exam, make_room('Room 101'), required=2)
        make_requirement(exam, make_room('Room 102'), required=3)
        response = self.client.get(reverse('exams:exam_list'))
        self.assertContains(response, 'Software Construction')
        self.assertEqual(response.context['exams'][0].total_required, 5)
        self.assertEqual(response.context['exams'][0].room_count, 2)


class RequirementTests(TestCase):
    def setUp(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)
        self.exam = make_exam()
        self.room = make_room()
        self.url = reverse('exams:exam_detail', args=[self.exam.pk])

    def test_add_requirement(self):
        response = self.client.post(
            self.url, {'room': self.room.pk, 'required_invigilators': '3'}
        )
        self.assertRedirects(response, self.url)
        requirement = self.exam.requirements.get()
        self.assertEqual(requirement.required_invigilators, 3)

    def test_zero_invigilators_is_rejected(self):
        response = self.client.post(
            self.url, {'room': self.room.pk, 'required_invigilators': '0'}
        )
        self.assertIn('required_invigilators', response.context['form'].errors)
        self.assertEqual(self.exam.requirements.count(), 0)

    def test_negative_invigilators_is_rejected(self):
        response = self.client.post(
            self.url, {'room': self.room.pk, 'required_invigilators': '-2'}
        )
        self.assertIn('required_invigilators', response.context['form'].errors)
        self.assertEqual(self.exam.requirements.count(), 0)

    def test_same_room_twice_in_one_exam_is_rejected(self):
        make_requirement(self.exam, self.room)
        response = self.client.post(
            self.url, {'room': self.room.pk, 'required_invigilators': '2'}
        )
        self.assertIn('room', response.context['form'].errors)
        self.assertEqual(self.exam.requirements.count(), 1)

    def test_exam_can_have_multiple_rooms(self):
        other_room = make_room('Room 102')
        self.client.post(self.url, {'room': self.room.pk, 'required_invigilators': '2'})
        self.client.post(self.url, {'room': other_room.pk, 'required_invigilators': '3'})
        self.assertEqual(self.exam.requirements.count(), 2)

    def test_edit_requirement(self):
        requirement = make_requirement(self.exam, self.room, required=2)
        response = self.client.post(
            reverse('exams:requirement_edit', args=[requirement.pk]),
            {'required_invigilators': '4'},
        )
        self.assertRedirects(response, self.url)
        requirement.refresh_from_db()
        self.assertEqual(requirement.required_invigilators, 4)

    def test_delete_requirement(self):
        requirement = make_requirement(self.exam, self.room)
        response = self.client.post(
            reverse('exams:requirement_delete', args=[requirement.pk])
        )
        self.assertRedirects(response, self.url)
        self.assertEqual(self.exam.requirements.count(), 0)


class DashboardCountTests(TestCase):
    def test_dashboard_shows_exam_and_room_counts(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)
        make_room('Room A')
        make_room('Room B')
        make_exam()
        response = self.client.get(reverse('accounts:coordinator_dashboard'))
        self.assertEqual(response.context['total_rooms'], 2)
        self.assertEqual(response.context['total_exams'], 1)