"""Независимые верхние состояния Claude используют установленные пороги гейта."""
import datetime
import json
import unittest

import cc_remote_limits as limits

NOW = 1800000000


def row(week, session=0, reset=7200, session_reset=3600):
    iso = lambda seconds: datetime.datetime.fromtimestamp(NOW + seconds, datetime.timezone.utc).isoformat()
    return dict(online=True, ts=NOW, five_hour=dict(pct=session, resets_at=iso(session_reset)),
                seven_day=dict(pct=week, resets_at=iso(reset)))


class States(unittest.TestCase):
    def states(self, local=None, remote=None, **policy):
        view = dict(threshold=90, weekly_cap=99, weekly_pause=True, pause={}, stale=False)
        view.update(policy)
        return limits.agent_limits(view, dict(accounts=local or {}, active=next(iter(local or {}), None)), remote or {}, now=NOW)

    def test_selected_remote_claude_ignores_older_local_snapshot(self):
        result = self.states({'old': row(100)}, {'current': row(99, reset=5 * 86400)})
        self.assertEqual(set(result), {'prod'})
        self.assertEqual(result['prod']['pct'], 99)
        self.assertEqual(result['prod']['resume_at'], NOW + 5 * 86400)
        self.assertTrue(result['prod']['waiting'])
        self.assertTrue(result['prod']['can_override'])

    def test_policy_threshold_is_not_hardcoded(self):
        self.assertEqual(self.states(remote={'r': row(95)}, weekly_cap=95)['prod']['threshold'], 95)
        self.assertEqual(self.states(remote={'r': row(98)}), {})

    def test_override_and_disabled_weekly_pause_do_not_claim_a_pause(self):
        self.assertFalse(self.states(remote={'r': row(99)}, pause={'override_prod': True})['prod']['waiting'])
        self.assertFalse(self.states(remote={'r': row(99)}, weekly_pause=False)['prod']['waiting'])
        self.assertTrue(self.states(remote={'r': row(100)}, weekly_pause=False)['prod']['waiting'])
        self.assertFalse(self.states({'a': row(99)}, pause={'override': True})['claude']['waiting'])
        self.assertTrue(self.states(remote={'r':row(100)},pause={'override_prod':True})['prod']['waiting'])


    def test_prod_guard_policy_carries_only_the_prod_override(self):
        # защита на сервере PROD получает флаг PROD, а не DEV
        import json, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            ns = {'cfg': lambda: dict(threshold=90, weekly_cap=99)}
            with mock.patch.object(limits.R, 'BASE', d):
                for state, want in ((dict(override=True), False), (dict(override_prod=True), True), ({}, False)):
                    with open(d + '/pause_state.json', 'w') as f:
                        json.dump(state, f)
                    self.assertEqual(limits.policy(ns, {}, True)['override'], want, state)

    def test_other_usable_local_account_does_not_report_an_engine_wait(self):
        result = self.states({'a': row(100), 'b': row(20)}, {'r': row(99)})
        self.assertNotIn('claude', result)
        self.assertIn('prod', result)

    def test_stale_local_does_not_hide_current_prod(self):
        result = self.states({'a': row(100)}, {'r': row(99)}, stale=True)
        self.assertEqual(set(result), {'prod'})

    def test_unknown_remote_and_reset_data_are_not_invented(self):
        self.assertEqual(self.states(remote={'r': dict(row(99), online=False)}), {})
        unknown = row(99);unknown['seven_day']['resets_at'] = None
        self.assertEqual(self.states(remote={'r': unknown})['prod']['resume_at'], 0)
        self.assertEqual(self.states(remote={'r': row(0)}), {})

    def test_later_of_both_blocking_windows_and_no_private_fields(self):
        data = row(99, session=100, session_reset=9000)
        data.update(email='private@example.test', token='fixture-private-value')
        result = self.states(remote={'r': data})
        self.assertEqual(result['prod']['resume_at'], NOW + 9000)
        self.assertEqual(result['prod']['windows'],[
            {'window':'5h','resume_at':NOW+9000}, {'window':'week','resume_at':NOW+7200}])
        self.assertNotIn('private', json.dumps(result))


    def test_confirmed_pause_remains_visible_without_fresh_percentages(self):
        remote_pause=dict(enabled=True,applied=True,blocked=True,resume_at=NOW+9000)
        result=limits.agent_limits(dict(stale=True,remote=True,pause=dict(active=True,resume_at=NOW+7200)),{}, {},remote_pause,now=NOW)
        self.assertEqual(set(result),{'prod'})
        self.assertEqual(result['prod']['window'],'pause')
        self.assertIsNone(result['prod']['pct'])
        remote_pause['applied']=False
        self.assertEqual(limits.agent_limits({}, {}, {},remote_pause,now=NOW),{})


    def test_fresh_reset_removes_old_weekly_banner_while_prod_is_still_capped(self):
        result=self.states({'a':row(0)}, {'r':row(99)}, pause=dict(active=True,resume_at=NOW-10))
        self.assertNotIn('claude',result)
        self.assertIn('prod',result)


    def test_weekly_reset_can_be_shown_when_the_five_hour_sample_is_missing(self):
        sample = row(100)
        sample.pop("five_hour")
        state = self.states(remote={"r": sample})["prod"]
        self.assertTrue(state["waiting"])
        self.assertTrue(state["hard"])
        self.assertEqual(state["windows"], [{"window": "week", "resume_at": NOW + 7200}])

    def test_one_expired_window_does_not_hide_the_other_hold(self):
        sample = row(100, session=100, session_reset=-300)
        state = self.states({"a": sample})["claude"]
        self.assertEqual(state["windows"], [{"window": "week", "resume_at": NOW + 7200}])

    def test_disabling_the_weekly_policy_does_not_hide_a_five_hour_hold(self):
        state = self.states({"a": row(99, session=94)}, weekly_pause=False)["claude"]
        self.assertTrue(state["waiting"])
        self.assertEqual(state["windows"], [{"window": "5h", "resume_at": NOW + 3600}])


if __name__ == "__main__":
    unittest.main()
