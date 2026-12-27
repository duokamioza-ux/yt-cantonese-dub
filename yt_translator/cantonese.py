"""Hong Kong Colloquial Cantonese (廣東話口語) conversion & prompt utilities.

Provides:
1. System prompts for LLM providers (Gemini / OpenAI) to produce authentic,
   natural Hong Kong spoken Cantonese suitable for real-time voice dubbing.
2. A zero-dependency Written-Chinese-to-Colloquial-Cantonese (書面語 -> 廣東話口語)
   post-processor so even the free built-in translation engine sounds genuinely
   like spoken Hong Kong Cantonese instead of stiff written Chinese.
"""

from __future__ import annotations

import re
from typing import Literal

CantoneseStyle = Literal["colloquial_yue", "written_zh_hk"]


def build_llm_translation_prompt(
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    context: list[str] | None = None,
) -> str:
    """Build a concise, high-precision system instruction for dubbing translation."""
    ctx_note = ""
    if context:
        recent = " | ".join(context[-3:])
        ctx_note = f"\nRecent prior lines for continuity (do NOT re-translate them): {recent}"

    if style == "written_zh_hk":
        return (
            "You are a professional Hong Kong broadcast dubbing translator.\n"
            f"Translate the input from {source_lang} into natural Hong Kong Traditional Chinese (書面語, zh-HK) "
            "that reads smoothly when spoken aloud in Cantonese.\n"
            "Rules:\n"
            "- Keep phrasing concise so spoken duration matches the original video timing.\n"
            "- Use Hong Kong terminology (e.g., 軟件, 網絡, 影片, 電郵, 資訊, 人工智能).\n"
            "- Output ONLY the translated Chinese text with natural punctuation. No explanations or quotes."
            f"{ctx_note}"
        )

    return (
        "You are an expert Hong Kong Cantonese voice-over dubbing translator.\n"
        f"Translate the input from {source_lang} into natural, authentic colloquial Hong Kong Cantonese (廣東話口語).\n"
        "Rules:\n"
        "- Sound like a native Hong Kong speaker explaining naturally (use 係、唔、嘅、咗、緊、喺、冇、佢、我哋、啲、咁、點解、乜嘢、睇、講、畀、好似, plus natural sentence-final particles like 啦、喎、呢、㗎、啫 where appropriate).\n"
        "- Use authentic Hong Kong vocabulary (e.g., 軟件, 影片, 手機, 人工智能, 傾偈, 搞掂).\n"
        "- Keep it concise and punchy for real-time voice dubbing so it fits the speaker's pace.\n"
        "- Preserve proper nouns, brands, and technical English terms naturally if Hong Kongers commonly say them in English (e.g., YouTube, AI, Python, iPhone).\n"
        "- Output ONLY the Cantonese text ready to be spoken aloud. No romanization, no notes, no quotation marks."
        f"{ctx_note}"
    )


def build_llm_audio_prompt(
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
) -> str:
    """Build prompt for direct multimodal audio -> (transcript + Cantonese) JSON."""
    style_desc = (
        "natural colloquial spoken Hong Kong Cantonese (廣東話口語, using 係/唔/嘅/咗/喺/冇/啲/咁)"
        if style == "colloquial_yue"
        else "natural Hong Kong Traditional Chinese (書面語, zh-HK)"
    )
    return (
        f"Listen to this audio clip (likely {source_lang}).\n"
        "1. Transcribe what is spoken accurately in the original language.\n"
        f"2. Translate it into {style_desc} suitable for real-time voice dubbing.\n"
        "If the clip is silent, only music, or contains no intelligible speech, return empty strings.\n"
        'Return STRICT JSON ONLY with keys "source_text" and "translated_text", e.g.:\n'
        '{"source_text": "Hello everyone", "translated_text": "大家好呀"}'
    )


# Ordered phrase replacements (longer, specific phrases first to prevent broken matches)
_PHRASE_MAP: list[tuple[str, str]] = [
    # Pronouns & demonstratives
    ("我們", "我哋"),
    ("你們", "你哋"),
    ("他們", "佢哋"),
    ("她們", "佢哋"),
    ("它們", "佢哋"),
    ("大家們", "大家"),
    ("人們", "啲人"),
    ("朋友們", "各位朋友"),
    ("這個", "呢個"),
    ("這些", "呢啲"),
    ("這裡", "呢度"),
    ("這裏", "呢度"),
    ("這邊", "呢邊"),
    ("這樣", "咁樣"),
    ("這麼", "咁"),
    ("這次", "今次"),
    ("這種", "呢種"),
    ("那個", "嗰個"),
    ("那些", "嗰啲"),
    ("那裡", "嗰度"),
    ("那裏", "嗰度"),
    ("那邊", "嗰邊"),
    ("那樣", "咁樣"),
    ("那麼", "咁"),
    ("那種", "嗰種"),
    ("哪裡", "邊度"),
    ("哪裏", "邊度"),
    ("哪個", "邊個"),
    ("哪些", "邊啲"),
    ("哪邊", "邊邊"),
    # Interrogatives
    ("為什麼", "點解"),
    ("為何", "點解"),
    ("怎麼樣", "點樣"),
    ("怎麼辦", "點算"),
    ("怎麼", "點解"),
    ("什麼時候", "幾時"),
    ("什麼", "乜嘢"),
    ("多少", "幾多"),
    ("有沒有", "有冇"),
    ("是不是", "係咪"),
    ("對不對", "啱唔啱"),
    ("行不行", "得唔得"),
    ("能不能", "得唔得"),
    ("可不可以", "可唔可以"),
    ("會不會", "會唔會"),
    ("要不要", "要唔要"),
    ("好不好", "好唔好"),
    # Negation & existence
    ("沒有", "冇"),
    ("沒辦法", "冇辦法"),
    ("沒問題", "冇問題"),
    ("沒關係", "唔緊要"),
    ("不要", "唔好"),
    ("不能", "唔可以"),
    ("不會", "唔會"),
    ("不知道", "唔知"),
    ("不清楚", "唔清楚"),
    ("不一樣", "唔一樣"),
    ("不太", "唔太"),
    ("不是", "唔係"),
    ("不用", "唔使"),
    ("不需要", "唔需要"),
    ("不敢", "唔敢"),
    ("不想", "唔想"),
    ("不喜歡", "唔鍾意"),
    ("不懂", "唔明"),
    ("不對", "唔啱"),
    ("不行", "唔得"),
    ("不錯", "唔錯"),
    ("沒錯", "冇錯"),
    ("沒事", "冇事"),
    # Common verbs & aspect
    ("正在", "緊"),
    ("已經", "已經"),
    ("就是", "就係"),
    ("也是", "都係"),
    ("都是", "都係"),
    ("還是", "定係"),
    ("或是", "或者係"),
    ("但是", "但係"),
    ("可是", "但係"),
    ("不過", "不過"),
    ("因為", "因為"),
    ("所以", "所以"),
    ("如果", "如果"),
    ("雖然", "雖然"),
    ("然後", "跟住"),
    ("接著", "跟住"),
    ("現在", "而家"),
    ("今天", "今日"),
    ("明天", "聽日"),
    ("昨天", "尋日"),
    ("今年", "今年"),
    ("剛才", "頭先"),
    ("馬上", "即刻"),
    ("立刻", "即刻"),
    ("一直", "一路"),
    ("一起", "一齊"),
    ("非常", "好"),
    ("十分", "非常"),
    ("特別", "特別"),
    ("真的", "真係"),
    ("其實", "其實"),
    ("好像", "好似"),
    ("看起來", "睇落"),
    ("聽起來", "聽落"),
    ("說起來", "講起"),
    ("知道", "知道"),
    ("覺得", "覺得"),
    ("喜歡", "鍾意"),
    ("想要", "想"),
    ("告訴", "話畀"),
    ("看到", "見到"),
    ("看見", "見到"),
    ("看著", "睇住"),
    ("看看", "睇下"),
    ("試試", "試下"),
    ("想想", "諗下"),
    ("聊天", "傾偈"),
    ("東西", "嘢"),
    ("事情", "嘢"),
    ("小孩", "細路"),
    ("孩子", "小朋友"),
    ("吃飯", "食飯"),
    ("喝水", "飲水"),
    ("睡覺", "瞓覺"),
    ("上班", "返工"),
    ("下班", "放工"),
    ("回家", "返屋企"),
    ("家裡", "屋企"),
    ("家裏", "屋企"),
    ("裡面", "入面"),
    ("裏面", "入面"),
    ("外面", "出面"),
    ("上面", "上面"),
    ("下面", "下面"),
    ("前面", "前面"),
    ("後面", "後面"),
    ("旁邊", "隔籬"),
    # HK regional tech & everyday vocabulary
    ("軟體", "軟件"),
    ("硬體", "硬件"),
    ("網路", "網絡"),
    ("視頻", "影片"),
    ("影片檔", "影片"),
    ("電腦程式", "電腦程式"),
    ("計程車", "的士"),
    ("公車", "巴士"),
    ("捷運", "地鐵"),
    ("手機", "手機"),
    ("訊息", "訊息"),
    ("資訊", "資訊"),
    ("質量", "質素"),
    ("博客", "網誌"),
    ("頻道", "頻道"),
    ("訂閱", "訂閱"),
    ("點贊", "讚好"),
    ("按讚", "讚好"),
    ("評論", "留言"),
    ("分享", "分享"),
]

# Protect common idioms / compounds where single-character substitutions should NOT apply
_PROTECTED_TERMS: list[str] = [
    "目的", "的確", "的士", "是否", "是非", "自是", "於是", "總是", "只是", "仍是", "乃是",
    "存在", "實在", "自在", "潛在", "現在", "所在", "在乎", "在意", "在於", "內在", "外在",
    "了解", "瞭解", "為了", "除了", "免不了", "不得了", "了不起", "了結",
    "其他", "他人", "利他", "排他", "給力", "補給", "供給", "自給",
    "說明", "說法", "說服", "小說", "傳說", "學說", "解說", "假說",
    "看法", "看來", "看重", "看待", "看管", "看守",
    "不是", "不斷", "不錯", "不僅", "不但", "不過", "不如", "不妨", "不免", "不乏", "不同",
    "幾乎", "其實", "甚至", "一些", "一點",
]


def written_to_colloquial_cantonese(text: str) -> str:
    """Convert standard Traditional Chinese (書面語) into natural HK colloquial Cantonese (廣東話口語).

    Uses protected compound masking so fixed terms (like 目的, 存在, 了解, 說明)
    are not mangled when replacing high-frequency function words (的->嘅, 是->係, 在->喺, 了->咗, 他->佢).
    """
    if not text or not text.strip():
        return text

    result = text.strip()

    # 1. Apply multi-character colloquial phrases first
    for src, dst in _PHRASE_MAP:
        if src in result:
            result = result.replace(src, dst)

    # 2. Mask protected compounds before single-character colloquialization
    placeholders: dict[str, str] = {}
    for idx, term in enumerate(_PROTECTED_TERMS):
        if term in result:
            token = f"\uE000{idx}\uE001"
            placeholders[token] = term
            result = result.replace(term, token)

    # 3. Careful contextual single-char transformations
    # Pronouns: 他 / 她 / 它 -> 佢
    result = re.sub(r"[他她它]", "佢", result)
    # Possessive / modifier 的 -> 嘅
    result = result.replace("的", "嘅")
    # Copula 是 -> 係
    result = result.replace("是", "係")
    # Locative 在 -> 喺
    result = result.replace("在", "喺")
    # Aspect 了 -> 咗 (when following a CJK character, not sentence-final modal particle 吧/啦)
    result = re.sub(r"([\u4e00-\u9fff])了(?=[，。！？、；：,\.!?\s]|$)", r"\1咗啦", result)
    result = re.sub(r"([\u4e00-\u9fff])了", r"\1咗", result)
    # Spoken verbs in everyday contexts
    result = re.sub(r"給(?=[我你佢大])", "畀", result)
    result = re.sub(r"說(?=[話明完出得過到起]|$|[，。！？])", "講", result)
    result = re.sub(r"看(?=[見到底完過出得清]|$|[，。！？])", "睇", result)
    result = re.sub(r"吃(?=[飯嘢完過]|$|[，。！？])", "食", result)
    result = re.sub(r"喝(?=[水茶酒咖啡]|$|[，。！？])", "飲", result)
    result = re.sub(r"這(?=[一兩三四五六七八九十幾樣次種邊度裡個啲])", "呢", result)
    result = re.sub(r"那(?=[一兩三四五六七八九十幾樣次種邊度裡個啲])", "嗰", result)
    # Negation 不 before common spoken verbs/adjectives
    result = re.sub(r"不(?=[係好會知想明得啱錯夠用使敢鍾可要夠多大小高快慢長短易難])", "唔", result)
    # Soften 嗎 -> 呀 / 咩, 吧 -> 啦
    result = result.replace("嗎？", "呀？").replace("嗎?", "呀?")
    result = result.replace("吧。", "啦。").replace("吧！", "啦！")
    # Clean up accidental doubles like 咗啦啦 or 係係
    result = result.replace("咗啦啦", "咗啦").replace("唔唔", "唔")

    # 4. Restore protected compounds
    for token, term in placeholders.items():
        result = result.replace(token, term)

    return result
