"""Small, explicit speech/answer catalogues. Unknown wording never grants consent."""
import re
import unicodedata


def clean(text):
    text = unicodedata.normalize('NFKC', text or '').casefold().replace('’', "'")
    # Combining vowel signs are meaningful in e.g. Hindi/Bengali; \w alone drops them.
    text = ''.join(c if c.isspace() or c == "'" or unicodedata.category(c)[0] in 'LNM' else ' ' for c in text)
    return ' '.join(text.split())


ANSWERS = {
    'fi': {'yes': {'kyllä', 'kyllä kiitos', 'joo'}, 'no': {'ei', 'ei kiitos', 'älä', 'peruuta'},
           'end': {'ei kiitos', 'siinä kaikki', 'riittää', 'lopeta kuuntelu', 'peruuta'}},
    'fr': {'yes': {'oui', "oui s'il vous plaît", 'oui merci'}, 'no': {'non', 'non merci', 'annule', 'annuler'},
           'end': {'non merci', "c'est tout", 'ça suffit', "arrête d'écouter", 'annule', 'annuler'}},
}

# Fixed, exact tokens only. AI-generated phrase packs never extend consent.
for _code, _yes, _no in (
    ('es', 'sí', 'no'), ('de', 'ja', 'nein'), ('it', 'sì', 'no'), ('pt', 'sim', 'não'),
    ('nl', 'ja', 'nee'), ('pl', 'tak', 'nie'), ('sv', 'ja', 'nej'), ('da', 'ja', 'nej'),
    ('nb', 'ja', 'nei'), ('no', 'ja', 'nei'), ('tr', 'evet', 'hayır'),
    ('ru', 'да', 'нет'), ('uk', 'так', 'ні'), ('ar', 'نعم', 'لا'), ('hi', 'हाँ', 'नहीं'),
    ('bn', 'হ্যাঁ', 'না'), ('ja', 'はい', 'いいえ'), ('ko', '네', '아니요'),
    ('zh', '是', '不'), ('th', 'ใช่', 'ไม่'),
    ('id', 'ya', 'tidak'), ('vi', 'vâng', 'không'), ('he', 'כן', 'לא'),
    ('el', 'ναι', 'όχι'), ('cs', 'ano', 'ne'), ('sk', 'áno', 'nie'), ('ro', 'da', 'nu'), ('hu', 'igen', 'nem'),
):
    ANSWERS[_code] = {'yes': {clean(_yes)}, 'no': {clean(_no)}, 'end': set()}

# More ways to say yes, no and "that's all". Whole replies only, and only ones that can't mean anything else.
for _code, _said in {
    'es': ('sí por favor,sí gracias,vale,claro', 'no gracias,cancela,cancelar', 'eso es todo,no gracias,deja de escuchar,cancela eso,cancela,cancelar'),
    'de': ('ja bitte,ja gerne,jawohl', 'nein danke,abbrechen', 'das ist alles,nein danke,hör auf zuzuhören,brich das ab,abbrechen'),
    'it': ('sì grazie,sì per favore,certo', 'no grazie,annulla', 'è tutto,no grazie,smetti di ascoltare,annulla'),
    'pt': ('sim por favor,sim obrigado,sim obrigada', 'não obrigado,não obrigada,cancela,cancelar', 'é tudo,é só isso,não obrigado,não obrigada,para de ouvir,cancela,cancelar'),
    'nl': ('ja graag,ja hoor,jazeker', 'nee dank je,nee bedankt,annuleer', 'dat is alles,nee dank je,nee bedankt,stop met luisteren,annuleer'),
    'pl': ('tak proszę,tak poproszę,jasne', 'nie dziękuję,anuluj', 'to wszystko,nie dziękuję,przestań słuchać,anuluj'),
    'sv': ('ja tack,japp', 'nej tack,avbryt', 'det var allt,nej tack,sluta lyssna,avbryt'),
    'da': ('ja tak,jep', 'nej tak,annuller', 'det var alt,nej tak,stop med at lytte,annuller'),
    'nb': ('ja takk,jepp', 'nei takk,avbryt', 'det var alt,nei takk,slutt å lytte,avbryt'),
    'tr': ('evet lütfen,olur', 'hayır teşekkürler,iptal,iptal et', 'hepsi bu,hayır teşekkürler,dinlemeyi bırak,iptal,iptal et'),
    'ru': ('да пожалуйста,да спасибо', 'нет спасибо,отмена', 'это всё,это все,нет спасибо,хватит слушать,отмена'),
    'uk': ('так будь ласка,так дякую', 'ні дякую,скасуй', 'це все,ні дякую,досить слухати,скасуй'),
    'ar': ('نعم من فضلك,أجل', 'لا شكرا,إلغاء', 'هذا كل شيء,لا شكرا,توقف عن الاستماع,إلغاء'),
    'hi': ('हां,जी हाँ,जी हां', 'जी नहीं,नहीं धन्यवाद,रद्द करो', 'बस इतना ही,नहीं धन्यवाद,सुनना बंद करो,रद्द करो'),
    'bn': ('হ্যাঁ অনুগ্রহ করে,জি হ্যাঁ', 'না ধন্যবাদ,বাতিল করো', 'এটুকুই,না ধন্যবাদ,শোনা বন্ধ করো,বাতিল করো'),
    'ja': ('うん,はい お願いします,お願いします', 'いや,いいえ 結構です,キャンセル', '以上です,いいえ 結構です,聞くのをやめて,キャンセル'),
    'ko': ('예,네 부탁해요,응', '아니,아니오,취소', '그게 다예요,아니요 괜찮아요,그만 들어,취소'),
    'zh': ('是的,好的,对,對', '不是,不用,不用了,不要,取消', '就这些,就這些,不用了,停止聆听,停止聆聽,取消'),
    'th': ('ใช่ครับ,ใช่ค่ะ,ได้', 'ไม่ใช่,ไม่ครับ,ไม่ค่ะ,ยกเลิก', 'แค่นี้,ไม่เป็นไร,หยุดฟัง,ยกเลิก'),
    'id': ('iya,ya tolong,ya silakan', 'tidak terima kasih,batal,batalkan', 'itu saja,tidak terima kasih,berhenti mendengarkan,batal,batalkan'),
    'vi': ('có,được,đúng', 'không cảm ơn,hủy,huỷ', 'vậy thôi,không cảm ơn,ngừng nghe,hủy,huỷ'),
    'he': ('כן בבקשה,כן תודה', 'לא תודה,בטל,ביטול', 'זה הכול,זה הכל,לא תודה,תפסיק להקשיב,בטל,ביטול'),
    'el': ('ναι παρακαλώ,ναι ευχαριστώ', 'όχι ευχαριστώ,ακύρωση', 'αυτό είναι όλο,όχι ευχαριστώ,σταμάτα να ακούς,ακύρωση'),
    'cs': ('ano prosím,jo', 'ne děkuji,zruš to,zrušit', 'to je vše,ne děkuji,přestaň poslouchat,zruš to,zrušit'),
    'sk': ('ano,áno prosím,ano prosim,áno ďakujem,ano dakujem,potvrdzujem', 'nie ďakujem,nie dakujem,zruš,zrus,zruš to,zrus to,nepotvrdzujem',
           'nie ďakujem,nie dakujem,to je všetko,to je vsetko,prestaň počúvať,prestan pocuvat,zruš,zrus,zruš to,zrus to'),
    'ro': ('da te rog,da mulțumesc', 'nu mulțumesc,anulează', 'asta e tot,nu mulțumesc,nu mai asculta,anulează'),
    'hu': ('igen kérem,igen köszönöm', 'nem köszönöm,mégse', 'ennyi volt,nem köszönöm,ne figyelj tovább,mégse'),
}.items():
    for _kind, _words in zip(('yes', 'no', 'end'), _said):
        ANSWERS[_code][_kind] |= {clean(word) for word in _words.split(',')}
ANSWERS['no'] = ANSWERS['nb']


def answer(text, language):
    catalog = ANSWERS.get((language or '').split('-')[0].split('_')[0].lower(), {})
    said = clean(text)
    return next((kind for kind in ('yes', 'no') if said in catalog.get(kind, set())), None)


def ending(text, language):
    return clean(text) in ANSWERS.get((language or '').split('-')[0].split('_')[0].lower(), {}).get('end', set())


def cancel(text, language=None):
    from .sessions import END

    said = re.sub(r'\bthankyou\b', 'thank you', clean(text))
    return bool(END.fullmatch(said)) or said in {'cancel', 'cancel that', 'cancel it', 'leave it', 'leave that',
                           'actually leave it', 'actually cancel that', 'never mind', 'nevermind'} or ending(text, language)


EXPLICIT_CANCEL = {'cancel', 'cancel that', 'cancel it', 'leave it', 'leave that', 'actually leave it',
                   'actually cancel that', 'never mind', 'nevermind'}
THANKS = re.compile(r"(?:(?:okay|ok|no|nope|nah|well|oh) )?(?:thanks|thank you|cheers)"
                    r"(?: (?:very much|a lot|so much|again|please|mate))?")


def explicit_cancel(text):
    """The person said to cancel (not just a sign-off such as "thanks" or "that's all")."""
    return re.sub(r'\bthankyou\b', 'thank you', clean(text)) in EXPLICIT_CANCEL


def thanks(text):
    """"" if this isn't only thanks; "thanks" for a plain thank-you; "decline" for "no thanks"."""
    said = re.sub(r'\bthankyou\b', 'thank you', clean(text))
    if not THANKS.fullmatch(said):
        return ""
    return "decline" if said.split()[0] in {'no', 'nope', 'nah'} else "thanks"


# A colon keeps arbitrary room/device names intact without guessing their grammar.
ALERTS = {
    'fi': {'Smoke detected': 'Savua havaittu', 'Carbon monoxide detected': 'Häkää havaittu',
           'Gas detected': 'Kaasua havaittu', 'Water leak detected': 'Vesivuoto havaittu',
           'Safety alarm': 'Turvahälytys', 'Tamper alarm': 'Peukalointihälytys', 'Alert': 'Hälytys',
           'Smoke': 'Savua havaittu', 'Alarm': 'Hälytys'},
    'fr': {'Smoke detected': 'Fumée détectée', 'Carbon monoxide detected': 'Monoxyde de carbone détecté',
           'Gas detected': 'Gaz détecté', 'Water leak detected': "Fuite d'eau détectée",
           'Safety alarm': 'Alarme de sécurité', 'Tamper alarm': 'Alarme de sabotage', 'Alert': 'Alerte',
           'Smoke': 'Fumée détectée', 'Alarm': 'Alarme'},
}


LABELS = ('Smoke detected', 'Carbon monoxide detected', 'Gas detected', 'Water leak detected',
          'Safety alarm', 'Tamper alarm', 'Alert', 'Alarm')


def _alert_words(language):
    """The alert labels for *language*: its own table here, else Sentient's sentence list once it's loaded."""
    code = language.lower().replace('_', '-')
    if catalog := ALERTS.get(code.split('-')[0]):
        return catalog
    from .phrases import loaded

    exact = getattr(loaded(code), 'exact', {})
    catalog = {label: exact[label] for label in LABELS if label in exact}
    if 'Smoke detected' in catalog:
        catalog['Smoke'] = catalog['Smoke detected']
    return catalog if 'Alarm' in catalog else {}


def safety_sentence(text, language, *, include_location=True):
    catalog = _alert_words(language)
    for original, translated in catalog.items():
        match = re.fullmatch(re.escape(original) + r'(?: in the |: )(.+?)[.!]*', text)
        if match:
            return f'{translated}: {match[1]}!' if include_location else translated + '!'
        if text.rstrip('.!') == original:
            return translated + '!'
    match = re.fullmatch(r'The (.+) has gone off!', text)
    if match and catalog:
        return f"{catalog['Alarm']}: {match[1]}!" if include_location else catalog['Alarm'] + '!'
    return None

FOLLOWUPS = {'fi': 'Voinko auttaa vielä jossakin?', 'sk': 'Môžem pomôcť ešte s niečím?', 'fr': 'Puis-je vous aider avec autre chose ?'}


def generic_question(text, language):
    code = (language or '').split('-')[0].lower()
    value = clean(text)
    return (code == 'fi' and ('vielä jossakin' in value or 'jotain muuta' in value)) or (code == 'fr' and 'autre chose' in value) or (
        code == 'sk' and ('ešte s niečím' in value or 'niečo iné' in value))


# Slovak guarded confirmations: fixed wording built from the checked actions, never translated by the AI, so the
# device, direction and values asked about are exactly those that will run. Names follow a colon or keep their own
# form, so no grammar is guessed. (#632)
def slovak(language):
    return (language or '').replace('_', '-').split('-')[0].lower() == 'sk'


_SK_VERBS = {
    'turn_on': 'zapnúť', 'turn_off': 'vypnúť', 'lock': 'zamknúť', 'unlock': 'odomknúť',
    'open_cover': 'otvoriť', 'close_cover': 'zatvoriť', 'stop_cover': 'zastaviť', 'set_temperature': 'nastaviť',
    'start': 'spustiť', 'stop': 'zastaviť', 'return_to_base': 'poslať do nabíjačky', 'trigger': 'spustiť',
    'media_next_track': 'preskočiť na ďalšiu skladbu na', 'media_previous_track': 'vrátiť predchádzajúcu skladbu na',
    'media_pause': 'pozastaviť', 'media_play': 'prehrať', 'media_stop': 'zastaviť',
}


def slovak_question(actions, name):
    """"Mám zapnúť Lampa?" for guarded actions; *name* gives an entity's own name."""
    parts = []
    for action in actions:
        text = f"{_SK_VERBS[action['action']]} {name(action['entity_id'])}"
        if 'temperature' in action:
            text += f" na {action['temperature']} stupňov"
        if 'brightness_pct' in action:
            text += f", jas {action['brightness_pct']} %"
        if 'color_temp_kelvin' in action:
            text += f", teplota farby {action['color_temp_kelvin']} K"
        if 'rgb_color' in action:
            text += f", farba RGB {', '.join(str(v) for v in action['rgb_color'])}"
        if 'effect' in action:
            text += f", efekt {action['effect']}"
        parts.append(text)
    return f"Mám {'; '.join(parts)}?"


def slovak_outcome(rows, name):
    """What each device reported. "Sent" is never called done."""
    said = []
    for row in rows:
        status = row['status']
        if status == 'verified':
            label = 'zariadenie hlási požadovaný stav'
        elif status == 'attempted':
            label = ('čas vypršal, prijatie požiadavky nie je potvrdené' if row.get('accepted') is False
                     else 'požiadavka odoslaná, výsledok zatiaľ nie je potvrdený')
        elif status in ('skipped', 'not_started') or status == 'failed' and row.get('dispatched') is False:
            label = 'požiadavka nebola odoslaná'
        else:
            label = 'požiadavka zlyhala, doručenie je neisté'
        said.append(f"{name(row['entity_id'])}: {label}.")
    return ' '.join(said) or 'Žiadne zariadenie sa nezmenilo.'


_SK_FIXED = {
    'Cancelled. No action was taken.': 'Zrušené. Nič sa nevykonalo.',
    'That confirmation has expired; please ask again': 'Potvrdenie vypršalo, požiadajte znova.',
    'That confirmation expired while waiting; please ask again': 'Potvrdenie vypršalo, požiadajte znova.',
    'That confirmation expired while checking permissions; please ask again': 'Potvrdenie vypršalo, požiadajte znova.',
    'A device changed while waiting; please ask again': 'Zariadenie sa medzitým zmenilo, požiadajte znova.',
    'There is no prepared action to confirm. Please tell me exactly what you want me to do.':
        'Nie je čo potvrdiť. Povedzte mi presne, čo mám urobiť.',
    'No devices were changed.': 'Žiadne zariadenie sa nezmenilo.',
}


def fixed_reply(text, language):
    return _SK_FIXED.get(text, text) if slovak(language) else text
