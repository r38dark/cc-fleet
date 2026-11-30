# время сброса 5ч налезало на подпись «Неделя» — колонка 5ч была уже своего содержимого.
# Замер делался в браузере (30 ширин от 320 до 2200 px, худшие данные «100%» и «88.88 88:88»); здесь — страж от возврата фиксированной узкой ширины.
import unittest

import cc_overview

SEL = 'html:root:root:root #fleetActiveAccounts.fleet-acc-mode .fleet-compact-window[data-window="session"]'


class SessionColumn(unittest.TestCase):
    def test_column_is_never_narrower_than_its_content(self):
        css = cc_overview.CSS
        rule = SEL + '{flex:0 0 auto;min-width:var(--cses)}'
        start = css.index(rule)
        self.assertIn('min-width:641px', css[css.rfind('@media', 0, start):start])

    def test_range_does_not_wrap(self):
        self.assertIn(SEL + ' .fleet-compact-range{white-space:nowrap}', cc_overview.CSS)

    def test_floor_covers_widest_content_per_range(self):
        css = cc_overview.CSS
        self.assertIn('--cses:128px', css)
        self.assertIn('--cses:118px', css)
        self.assertNotIn('--cses:86px', css)

    def test_model_and_effort_labels_use_the_same_columns_for_all_providers(self):
        import cc_agy_ui
        css = cc_overview.CSS
        self.assertNotIn('--cmod:', cc_agy_ui.CSS)
        self.assertNotIn('.fleet-compact-label{display:none}', css)
        self.assertIn('--ceff:100px', css)


class SendIcon(unittest.TestCase):
    def test_send_button_is_enter_key_icon_not_up_arrow(self):
        """кнопка отправки в консоль — значок клавиши Enter (↵), а не стрелка вверх."""
        self.assertNotIn("send.textContent='↑'", cc_overview.JS)
        i = cc_overview.JS.index("send.innerHTML='<svg")
        self.assertIn('<polyline points="9 10 4 15 9 20"/><path d="M20 4v7a4 4 0 0 1-4 4H4"/>', cc_overview.JS[i:i + 400])
        self.assertIn('#fleetSend svg{', cc_overview.CSS)


class ConsoleActionButtons(unittest.TestCase):
    """«Сжать контекст» и «Новая сессия» на вкладках Claude DEV и PROD, а не только у Codex (и не только в сложенной карточке)."""

    def setUp(self):
        import cc_limits
        self.page = cc_limits.PAGE

    def test_buttons_are_always_visible_on_claude_prod_and_codex_tabs(self):
        # на PROD кнопок не было, пока Claude на PROD не запущен — теперь видны всегда; кнопки остановки консоли нет
        self.assertIn("function ctActsSync(){const k=consCur(),show=k==='claude'||k==='prod'||k==='codex';", self.page)
        self.assertNotIn("ctActsClaude", self.page)
        self.assertNotIn('id="ctStop"', self.page)
        i = self.page.index("async function ccConsole(P){")
        self.assertIn("ctActsSync();", self.page[i:i + 260])      # пересчёт на каждом опросе, не только после ответа сервера

    def test_phone_tabs_share_the_whole_row(self):
        # телефон (62686): вкладки моделей растянуты на всю ширину ряда, а не уезжают вправо
        self.assertIn("html:root:root .fleet-console-toolbar #cTabs>.ctab{flex:1 1 auto;min-width:0;justify-content:center}", self.page)

    def test_each_tab_runs_its_own_command(self):
        self.assertIn("function consActCmd(cmd,anchor){const s=consCur();return s==='codex'?cxConsCmd(cmd,anchor):s==='prod'?prodSessionCmd(cmd,anchor):sessionCmd(cmd,anchor||", self.page)
        self.assertIn("text:cmd==='compact'?'/compact':'/clear'", self.page)       # PROD: команда уходит в консоль PROD
        self.assertIn("askProdCompact", self.page)                                 # подтверждение перед сжатием, как у DEV и Codex
        self.assertIn("addEventListener('click',()=>consActCmd('compact'))", self.page)

    def test_tab_refresh_does_not_reset_titles_to_codex(self):
        i = self.page.index("function consTabs(){")
        self.assertNotIn("'cxcNewTip'", self.page[i:i + 1200])   # consTabs зовут часто: раньше он каждый раз ставил «Новая сессия Codex» на вкладках Claude
        self.assertIn("ctActsSync();  // подсказки кнопок", self.page[i:i + 1200])

    def test_titles_follow_the_tab(self):
        i = self.page.index("function ctActsSync()")
        body = self.page[i:i + 700]
        self.assertIn("k==='codex'?'cxcCompactTip':'compactTitle'", body)    # у Codex свои подсказки, у Claude — свои; пересчёт при каждой смене вкладки
        self.assertIn("k==='codex'?'cxcNewTip':'newSessionTitle'", body)

class AccountRows(unittest.TestCase):
    def test_all_providers_use_a_single_full_width_column(self):
        css = cc_overview.CSS
        rules = [line for line in css.splitlines()
                 if line.startswith('html:root:root:root #fleetActiveAccounts.fleet-acc-mode #fleetLiveRows{display:grid;')]
        self.assertEqual(len(rules), 1)
        self.assertIn('grid-template-columns:minmax(0,1fr)', rules[0])
        self.assertNotIn('#fleetLiveRows{grid-template-columns:repeat(2', css)


class TileWidthTests(unittest.TestCase):
    """Окна аккаунтов одной ширины: список «ag-live-*» без тела не должен склеиваться с соседним правилом и давать плиткам
    работающего агента display:inline-flex (ширина по содержимому)."""

    def test_live_selectors_are_not_glued_to_the_range_rule(self):
        css = cc_overview.CSS
        self.assertNotIn('.ag-live-claude #fleetActiveAccounts.fleet-acc-mode .fleet-compact-account.claude,', css)
        self.assertNotIn('.ag-live-codex #fleetActiveAccounts.fleet-acc-mode .fleet-compact-account.codex,', css)
        self.assertIn('.fleet-compact-window[data-window="session"] .fleet-compact-range{display:inline-flex', css)

    def test_every_selector_list_line_ending_with_comma_is_followed_by_a_selector(self):
        """Общая защита: после строки на запятую не должен идти комментарий или пустая строка (такая склейка и дала баг)."""
        lines = cc_overview.CSS.split("\n")
        for i, line in enumerate(lines[:-1]):
            if line.rstrip().endswith(",") and line.lstrip().startswith("html:root"):
                nxt = lines[i + 1].lstrip()
                self.assertTrue(nxt and not nxt.startswith("/*"), "после «%s…» идёт комментарий или пусто" % line.strip()[:70])


class LiveFrameTests(unittest.TestCase):
    """Зелёная рамка работающего агента в полосе «Активные аккаунты» не должна пропадать под обнулением тени ячейки."""

    RESET = 'html:root:root:root #fleetActiveAccounts.fleet-acc-mode .fleet-compact-account{box-sizing:border-box;'
    FRAME = 'box-shadow:inset 0 0 0 1px #49d6aa}'

    def test_claude_and_codex_frames_come_after_the_shadow_reset(self):
        css = cc_overview.CSS
        reset = css.index(self.RESET)
        for eng in ('claude', 'codex'):
            rule = 'html:root:root:root.ag-live-%s #fleetActiveAccounts.fleet-acc-mode .fleet-compact-account.%s{%s' % (eng, eng, self.FRAME)
            self.assertIn(rule, css, 'нет рамки работающего агента для ' + eng)
            self.assertGreater(css.index(rule), reset, 'рамка ' + eng + ' должна стоять после обнуления тени')

    def test_prod_frame_beats_the_shadow_reset(self):
        import cc_remote_ui
        rule = 'html:root:root:root.ag-live-prod #fleetActiveAccounts.fleet-acc-mode .fleet-compact-account.prod{' + self.FRAME
        self.assertIn(rule, cc_remote_ui.CSS)


if __name__ == '__main__':
    unittest.main()
