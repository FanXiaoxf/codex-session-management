"""Alert lifecycle tests using synthetic snapshots only."""

import unittest
from unittest.mock import patch

from pulse_alerts import AlertQueue
from verify_jump import desktop_route


ALPHA = "a" * 64
BETA = "b" * 64
FINISHED = ("本轮结束", "失败", "已中断")


def row(status="运行中", tid="a", **fields):
    return dict({"id": tid, "project_key": ALPHA, "turn": "turn-1", "status": status,
                 "updated": 100, "questions": 0, "openable": True}, **fields)


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.queue = AlertQueue()

    def test_desktop_route_requires_exact_target_even_when_client_thread_id_differs(self):
        tid = "00000000-1111-2222-3333-444444444444"
        prefix = b"[electron-message-handler] IAB_LIFECYCLE received browser sidebar owner sync "
        line = prefix + b"conversationId=client-new-thread:unrelated ownerRoutePath=/local/" + tid.encode()
        self.assertTrue(desktop_route(line + b" windowId=1", tid))
        self.assertFalse(desktop_route(line + b"x windowId=1", tid))
        self.assertFalse(desktop_route(line.replace(b"/local/", b"/other/"), tid))
        self.assertFalse(desktop_route(line.replace(prefix, b""), tid))

    def test_first_snapshot_only_alerts_actionable_requests(self):
        quiet = [row(status, f"old-{i}") for i, status in enumerate(
            (*FINISHED, "权限检查", "运行中", "未知", "待核实"))]
        approval = row("待审批", "request")
        question = row("待回复", "input", questions=1)
        review = row("核实审批", "review")
        self.queue.update(quiet + [review, question, approval])
        self.assertEqual(self.queue.items, [approval, question, review])

    def test_opening_a_request_does_not_resolve_it(self):
        for status in ("待回复", "待审批", "核实审批", *FINISHED):
            with self.subTest(status=status):
                q = AlertQueue()
                q.update([row()])
                q.update([row(status)])
                q.opened("a")
                self.assertEqual(q.items, [] if status in FINISHED else [row(status)])
                q.update([row("运行中")])
                self.assertEqual(q.items, [])

    def test_each_terminal_transition_and_skipped_running_snapshot(self):
        for status in FINISHED:
            with self.subTest(status=status):
                queue = AlertQueue()
                queue.update([row()])
                first = row(status, updated=101)
                queue.update([first])
                self.assertEqual(queue.items, [first])
                queue.dismiss(first["id"])
                self.assertEqual(queue.items, [])
                queue.update([dict(first, updated=102)])
                self.assertEqual(queue.items, [])
                second = dict(first, turn="turn-2", updated=103)
                queue.update([second])
                self.assertEqual(queue.items, [second])

    def test_repeated_snapshot_and_clock_change_are_not_new_events(self):
        approval = row("待审批")
        self.queue.update([approval])
        self.queue.update([dict(approval)])
        self.assertEqual(self.queue.items, [approval])
        self.queue.dismiss(approval["id"])
        self.queue.update([dict(approval, updated=200)])
        self.queue.update([dict(approval, updated=300)])
        self.assertEqual(self.queue.items, [])
        self.queue.update([row("权限检查")])
        self.assertEqual(self.queue.items, [])
        self.queue.update([approval])
        self.assertEqual(self.queue.items, [approval])

    def test_more_unanswered_questions_reopens_dismissed_alert(self):
        first = row("待回复", questions=1)
        self.queue.update([first])
        self.queue.dismiss(first["id"])
        self.queue.update([dict(first, updated=110)])
        self.assertEqual(self.queue.items, [])
        more = dict(first, questions=2, updated=120)
        self.queue.update([more])
        self.assertEqual(self.queue.items, [more])
        self.queue.update([row("运行中", updated=130)])
        self.assertEqual(self.queue.items, [])

    def test_partial_reply_and_replacement_with_the_same_count(self):
        question = row("待回复", questions=2, request_ids=(("abc", 0), ("abc", 1)))
        self.queue.update([question])
        self.queue.dismiss("a")
        self.queue.update([dict(question, questions=1, request_ids=(("abc", 1),))])
        self.assertEqual(self.queue.items, [])
        replacement = dict(question, questions=1, request_ids=(("xyz", 0),))
        self.queue.update([replacement])
        self.assertEqual(self.queue.items, [replacement])

    def test_missing_history_on_start_and_late_index_recovery(self):
        self.queue.update([row("未知", turn=None)])
        completed = row("本轮结束", completed_at=100)
        self.queue.update([completed])
        self.assertEqual(self.queue.items, [])
        self.queue.update([row("待核实", completed_at=100)])
        self.queue.update([completed])
        self.assertEqual(self.queue.items, [])
        question = row("待回复", turn="t2")
        self.queue.update([question])
        self.queue.update([row("待核实", turn=None)])
        self.assertEqual(self.queue.items, [question])
        self.queue.update([row("运行中", turn="t2")])
        self.assertEqual(self.queue.items, [])

    def test_new_short_task_between_polls_without_replaying_old_projects(self):
        with patch("pulse_alerts.time.time", return_value=1000):
            self.queue.update([row("运行中")], frozenset({ALPHA}))
        fresh = row("本轮结束", "new", completed_at=1001)
        past = row("本轮结束", "past", completed_at=123)
        another = row("本轮结束", "hidden", project_key=BETA, completed_at=1005)
        self.queue.update([past, fresh, another], frozenset({ALPHA}))
        self.assertEqual(self.queue.items, [fresh])
        self.queue.update([past, fresh, another])
        self.assertEqual(self.queue.items, [fresh])

    def test_priority_over_newer_completions(self):
        for final_status in ("本轮结束", "已中断"):
            with self.subTest(final_status=final_status):
                queue = AlertQueue()
                priority = [row(status, str(i), updated=101+i) for i, status in enumerate(
                    ("待审批", "待回复", "核实审批", "失败", final_status))]
                queue.update([row(tid=r["id"]) for r in priority])
                queue.update(list(reversed(priority)))
                self.assertEqual(queue.items, priority)

    def test_status_change_replaces_alert_and_disappearance_clears_it(self):
        self.queue.update([row("核实审批")])
        self.queue.update([row("待审批")])
        self.assertEqual(self.queue.items, [row("待审批")])
        self.queue.update([row("权限检查")])
        self.assertEqual(self.queue.items, [])
        self.queue.update([row("运行中")])
        self.queue.update([row("本轮结束")])
        self.assertEqual(self.queue.items, [row("本轮结束")])
        self.queue.update([])
        self.assertEqual(self.queue.items, [])

    def test_restrict_drops_alerts_and_prior_state_for_excluded_projects(self):
        selected = frozenset({ALPHA})
        a = row("待回复", "a", questions=1)
        b = row("待审批", "b", project_key=BETA)
        c = row("运行中", "c", project_key=BETA)
        self.queue.update([a, b, c])
        self.queue.restrict(selected)
        self.assertEqual(self.queue.items, [a])
        # A completion while out of scope is history on re-entry.
        self.queue.update([a, dict(c, status="本轮结束")], selected=None)
        self.assertEqual(self.queue.items, [a])
        self.queue.update([a, b, c], selected=selected)
        self.assertEqual(self.queue.items, [a])
        self.queue.update([a], selected=frozenset({BETA}))
        self.assertEqual(self.queue.items, [])

    def test_same_visible_event_keeps_read_state_when_project_path_resolves(self):
        self.queue.update([row()])
        done = row("本轮结束", parent_id="root")
        self.queue.update([done])
        resolved = dict(done, project_key=BETA)
        self.queue.update([resolved])
        self.assertEqual(self.queue.items, [resolved])
        self.assertFalse(self.queue.launched("a"))
        self.assertEqual(self.queue.items, [resolved])
        self.queue.dismiss("a")
        self.queue.update([done])
        self.assertFalse(self.queue.items)
        self.queue.update([row("待回复")])
        self.queue.update([row("待回复", project_key=BETA)], selected=frozenset({ALPHA}))
        self.assertFalse(self.queue.items)

    def test_non_openable_tasks_never_become_jump_targets(self):
        child = row("运行中", "child", openable=False)
        self.queue.update([child])
        for status in ("待审批", "待回复", "核实审批", *FINISHED):
            with self.subTest(status=status):
                self.queue.update([dict(child, status=status)])
                self.assertEqual(self.queue.items, [])


if __name__ == "__main__":
    unittest.main()
