"""Обратный отсчёт лимитов в центре консолей Claude DEV, Claude PROD и Codex:
настоящий JS из cc_limits.py под node с подделкой документа."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
SRC = (HERE / "cc_limits.py").read_text(encoding="utf-8")


def cut(pattern, what):
    m = re.search(pattern, SRC, re.S | re.M)
    assert m, "в cc_limits.py не найдено: " + what
    return m.group(0)


def node(js):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.js")
        Path(p).write_text(js, encoding="utf-8")
        r = subprocess.run(["node", p], capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise AssertionError(r.stderr[-800:])
        return json.loads(r.stdout)


FUNC = cut(r"^function mergeQuotaState.*?^function ccpPartStrip\(\)\{.*?^\}$", "shared quota UI")
TIMER_STRINGS = cut(r"^  ccpsReset5h:.*?$", "countdown translations")

HARNESS = r'''
const els={};
let clockNow=NOW_JSON;Date.now=()=>clockNow;
const mkEl=()=>({hidden:false,style:{},dataset:{},classList:{toggle(){}},title:'',children:[],appendChild(c){this.children.push(c)}});
const wrap=mkEl();Object.assign(wrap,{clientLeft:0,clientTop:0,getBoundingClientRect:()=>({left:100,top:50}),querySelectorAll:()=>[]});
const group=mkEl();els.fleetQuotaBanners=group;
const document={documentElement:{classList:{contains:()=>FULLSCREEN_JSON}},querySelector:()=>wrap,getElementById:id=>els[id]||null,
 createElement(){const e=mkEl();Object.defineProperties(e,{id:{set(v){this._id=v;els[v]=this},get(){return this._id}},
 innerHTML:{set(v){this.html=v;if(v.includes('ccps-state'))this.children=[mkEl(),mkEl(),mkEl()];
 if(v.includes('ccp-body'))this.children=[mkEl(),{children:[mkEl(),mkEl()]},mkEl()]},get(){return this.html||''}}});return e}};
const window={FLEET_TZ:'Asia/Irkutsk'},setInterval=()=>0,matchMedia=()=>({matches:false}), LANG='ru';
const PANES=PANES_JSON.map(p=>({k:p.k,hid:!!p.hid,box:{classList:{toggle(){}},offsetParent:p.off?null:{},getBoundingClientRect:()=>({left:p.l,top:p.t,width:p.w,height:400})}}));
const T={ccpBannerOverride:'Автопауза отключена вручную',ccpBannerUntil:at=>'до '+at,ccpBanner5h:'Лимит на 5 часов',ccpBannerWeek:'Недельный лимит',ccpBannerReset:at=>'сброс '+at,ccpsPaused:'Пауза по лимитам',ccpBtnOn:'Включить паузу',ccpBtnOff:'Отключить паузу',
  limxPause:at=>'пауза по лимитам'+(at?' до '+at:''),limxOutWeek:at=>'лимит недели исчерпан'+(at?' до '+at:''),limxOut5h:at=>'лимит 5 ч исчерпан'+(at?' до '+at:''),limxOut:at=>'лимит исчерпан'+(at?' до '+at:''), TIMER_STRINGS_HERE};
const tr=(k,...a)=>typeof T[k]==='function'?T[k](...a):T[k];
const ccpEsc=String,actions=[];
const ccpToggle=(act,btn,k)=>actions.push([k,act]),cxlpToggle=off=>actions.push(['codex',off]),agyToggle=off=>actions.push(['agy',off]);
window.agyQuotaToggle=agyToggle;
let ccpData=DATA_JSON, cxlpData, agyQuotaData;
FUNC_HERE
cxlpData=mergeQuotaState(...CX_JSON);agyQuotaData=mergeQuotaState(...AGY_JSON);
ccpPartStrip();
clockNow+=ADVANCE_JSON;if(ADVANCE_JSON)ccpPartStrip();
const overlays=Object.values(els).filter(e=>e.id?.startsWith('ccps')&&e.id!=='ccps'&&!e.hidden);
const banners=group.children.filter(e=>!e.hidden);
const active=FULLSCREEN_JSON?overlays:banners;
for(const e of active){const btn=e.children[2];if(!btn.hidden)btn.onclick();}
console.log(JSON.stringify({
 overlays:overlays.map(e=>({id:e.id,html:e.children[1].innerHTML,caption:e.children[0].textContent,kind:e.dataset.kind,top:e.style.top,left:e.style.left,height:e.style.height,action:!e.children[2].hidden})),
 banners:banners.map(e=>({id:e.id,title:e.children[1].children[0].textContent,reason:e.children[1].children[1].textContent,action:!e.children[2].hidden})),actions,
}));
'''


NOW = 1800000000


def run(data=None, panes=("prod",), cx=(None, None), agy=(None, None), advance=0, fullscreen=False):
    viewport = [{"k": key, "l": 100 + 600 * i, "t": 50, "w": 600}
                for i, key in enumerate(panes)]
    js = (HARNESS.replace("FUNC_HERE", FUNC).replace("TIMER_STRINGS_HERE", TIMER_STRINGS)
          .replace("DATA_JSON", json.dumps(data)).replace("CX_JSON", json.dumps(cx))
          .replace("AGY_JSON", json.dumps(agy)).replace("NOW_JSON", str(NOW * 1000))
          .replace("ADVANCE_JSON", str(advance)).replace("PANES_JSON", json.dumps(viewport))
          .replace("FULLSCREEN_JSON", json.dumps(fullscreen)))
    return node(js)


def claude(pct, waiting=True, override=False, reset=NOW + 7200):
    return {"window":"week", "pct":pct, "waiting":waiting, "override":override,
            "can_override":pct < 100, "resume_at":reset}


@unittest.skipUnless(shutil.which("node"), "нет node")
class PauseStrip(unittest.TestCase):
    def test_all_providers_have_the_same_caption_and_only_their_own_countdown(self):
        data = {"claude_limits":{"prod":claude(100), "claude":claude(99)}}
        hard = {"active":True, "hard":True, "windows":[300], "resume_at":NOW + 120}
        result = run(data, ("prod","claude","codex","agy"), (None, hard), (hard, None))
        self.assertEqual([(o["id"],o["kind"],o["left"],o["height"]) for o in result["overlays"]],
                         [("ccps0","out","0px","400px"), ("ccps1","pause","600px","400px"),
                          ("ccps2","out","1200px","400px"), ("ccps3","out","1800px","400px")])
        for overlay in result["overlays"]:
            self.assertEqual(overlay["caption"], "Пауза по лимитам")
            self.assertIn('role="timer"',overlay["html"])
        self.assertEqual(result["actions"], [["claude","off"]])

    def test_codex_prefers_the_dispatch_hold_to_an_inactive_notice(self):
        pause = {"active":True, "paused":True, "windows":[10080], "resume_at":NOW + 86400, "can_override":True}
        result = run(panes=("codex",), cx=(pause,{"active":False}))
        self.assertIn("1 д 00:00:00", result["overlays"][0]["html"])
        self.assertEqual(result["actions"], [["codex",True]])

    def test_hard_notice_retains_the_other_dispatch_window(self):
        pause = {"active":True, "paused":True, "windows":[10080,300],
                 "resets":{"300":NOW+61,"10080":NOW+86400}, "resume_at":NOW+86400, "can_override":True}
        notice = {"active":True, "hard":True, "windows":[10080], "resume_at":NOW+86400}
        result = run(panes=("codex",), cx=(pause,notice), advance=1000)
        html = result["overlays"][0]["html"]
        self.assertIn("00:01:00",html)
        self.assertIn("23:59:59",html)
        self.assertLess(html.index("5 часов"),html.index("Неделя"))
        self.assertEqual(result["actions"], [])

    def test_no_fake_countdown_on_override_and_restore_goes_to_the_correct_providers(self):
        state = {"active":True,"paused":False,"override":True,"can_override":True}
        result = run({"claude_limits":{"prod":claude(99,waiting=False,override=True)}},
                     ("prod","codex","agy"), (None,state), (None,state))
        self.assertEqual(result["actions"],[["prod","on"],["codex",False],["agy",False]])
        self.assertEqual(result["overlays"], [])
        self.assertTrue(all("Автопауза отключена вручную" in panel["title"] for panel in result["banners"]))
        self.assertEqual(run({"claude_limits":{}}, ("claude","codex","agy"))["overlays"], [])

    def test_unknown_reset_does_not_inherit_the_other_windows_time(self):
        pause = {"active":True,"paused":True,"windows":[300,10080],"resume_at":NOW+7200,
                 "resets":{"10080":NOW+7200}}
        html = run(panes=("agy",), agy=(pause,None))["overlays"][0]["html"]
        self.assertIn("Время уточняется",html)
        self.assertEqual(html.count("02:00:00"),1)

    def test_top_panel_uses_the_same_windows_and_keeps_only_one_active_control(self):
        pause = {"active":True,"paused":True,"windows":[300,10080],"can_override":True,
                 "resume_at":NOW+7200,"resets":{"10080":NOW+7200,"300":NOW+200},"percentages":{"300":94,"10080":99}}
        args = dict(panes=("codex",), cx=(pause,None))
        result = run(**args)
        self.assertEqual(result["banners"][0]["id"], "quotaBanner-codex")
        self.assertIn("Пауза по лимитам до", result["banners"][0]["title"])
        self.assertIn("Лимит на 5 часов 94% · сброс", result["banners"][0]["reason"])
        self.assertIn("Недельный лимит 99% · сброс", result["banners"][0]["reason"])
        self.assertFalse(result["overlays"][0]["action"])
        self.assertTrue(run(**args,fullscreen=True)["overlays"][0]["action"])
        self.assertEqual(result["actions"], [["codex", True]])

    def test_console_footer_is_removed(self):
        self.assertIn('id="fleetQuotaBanners"', SRC)
        overview = (HERE / "cc_overview.py").read_text()
        self.assertNotIn("fleet-input-status", overview)
        self.assertIn("fleet-input-announcement", overview)


if __name__ == "__main__":
    unittest.main()
