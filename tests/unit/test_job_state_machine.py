import pytest

from app.models.job import JobStatus, is_valid_transition


class TestJobStateMachine:
    def test_created_to_queued(self):
        assert is_valid_transition(JobStatus.CREATED, JobStatus.QUEUED) is True

    def test_queued_to_running(self):
        assert is_valid_transition(JobStatus.QUEUED, JobStatus.RUNNING) is True

    def test_running_to_success(self):
        assert is_valid_transition(JobStatus.RUNNING, JobStatus.SUCCESS) is True

    def test_running_to_failed(self):
        assert is_valid_transition(JobStatus.RUNNING, JobStatus.FAILED) is True

    def test_running_to_timeout(self):
        assert is_valid_transition(JobStatus.RUNNING, JobStatus.TIMEOUT) is True

    def test_running_to_cancelled(self):
        assert is_valid_transition(JobStatus.RUNNING, JobStatus.CANCELLED) is True

    def test_success_is_terminal(self):
        assert is_valid_transition(JobStatus.SUCCESS, JobStatus.RUNNING) is False
        assert is_valid_transition(JobStatus.SUCCESS, JobStatus.QUEUED) is False
        assert is_valid_transition(JobStatus.SUCCESS, JobStatus.FAILED) is False

    def test_cancelled_is_terminal(self):
        assert is_valid_transition(JobStatus.CANCELLED, JobStatus.RUNNING) is False

    def test_dead_letter_is_terminal(self):
        assert is_valid_transition(JobStatus.DEAD_LETTER, JobStatus.QUEUED) is False

    def test_invalid_backward_transition(self):
        assert is_valid_transition(JobStatus.RUNNING, JobStatus.CREATED) is False

    def test_invalid_skip(self):
        assert is_valid_transition(JobStatus.CREATED, JobStatus.SUCCESS) is False

    def test_failed_to_retrying(self):
        assert is_valid_transition(JobStatus.FAILED, JobStatus.RETRYING) is True

    def test_failed_to_dead_letter(self):
        assert is_valid_transition(JobStatus.FAILED, JobStatus.DEAD_LETTER) is True
