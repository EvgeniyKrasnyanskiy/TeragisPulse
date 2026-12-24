import re
import logging
from difflib import SequenceMatcher
from typing import Tuple, List, Optional

try:
    from constants import physicist_dict, first_ro_dict, second_ro_dict
except ImportError:
    physicist_dict = {'Физик': '☢'}
    first_ro_dict = {'Врач': '🧑‍⚕'}
    second_ro_dict = {}

logger = logging.getLogger(__name__)

def del_initials(text: str) -> str:
    """Удаляет инициалы в конце строки (например, 'Иванов И.И.')."""
    # Регулярное выражение для поиска инициалов в конце строки
    pattern = r'\s[А-Яа-я]\s*\.?\s*[А-Яа-я]\s*\.?\s?$'

    # Заменяем найденное совпадение на пустую строку
    result = re.sub(pattern, '', text)

    return result.strip()

def levenshtein_distance(s1: str, s2: str) -> int:
    """Вычисляет расстояние Левенштейна между двумя строками."""
    if len(s1) < len(s2):
        return levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)

    previous_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row

    return previous_row[-1]

def fuzzy_match_tokens(query: str, target_text: str) -> float:
    """Рассчитывает нечеткое совпадение токенов на основе Левенштейна (0.0 - 1.0)."""
    q_tokens = [t.lower() for t in query.split() if t]
    p_tokens = [t.lower() for t in target_text.split() if t]

    if not q_tokens or not p_tokens:
        return 0.0

    total_score = 0.0
    for q_tok in q_tokens:
        best_tok_score = 0.0
        for p_tok in p_tokens:
            if q_tok == p_tok:
                score = 1.0
            elif p_tok.startswith(q_tok) or q_tok.startswith(p_tok):
                score = min(len(q_tok), len(p_tok)) / max(len(q_tok), len(p_tok)) * 0.8
            else:
                dist = levenshtein_distance(q_tok, p_tok)
                max_len = max(len(q_tok), len(p_tok))
                score = (max_len - dist) / max_len if max_len > 0 else 0.0

            if score > best_tok_score:
                best_tok_score = score
        total_score += best_tok_score

    return total_score / len(q_tokens)

def match_doctor_surname(comment: Optional[str], doctors_list: List[str], threshold: float = 0.75) -> str:
    """Ищет наиболее похожую фамилию врача из списка в первых словах комментария."""
    if not comment or not doctors_list:
        return "-"

    normalized = comment.replace("/", " ").replace("\\", " ").replace(")", " ").replace("(", " ")
    words = normalized.split()[:5]

    best_match = "-"
    highest_score = 0.0

    for word in words:
        clean = "".join(filter(str.isalpha, word))
        if len(clean) < 3:
            continue

        clean_lower = clean.lower()
        for doc in doctors_list:
            doc_lower = doc.lower()
            score = SequenceMatcher(None, clean_lower, doc_lower).ratio()
            if score > highest_score and score >= threshold:
                highest_score = score
                best_match = doc.strip().capitalize()

            if score == 1.0:
                return best_match

    return best_match

def identification_func(note: str) -> Tuple[str, str, str, str]:
    """
    Разбирает строку заметки и идентифицирует врача, физика и укладку.
    
    Args:
        note: Строка заметки из БД (например, "Иванов/Петров\nУкладка")
        
    Returns:
        Tuple[str, str, str, str]: (Врач, Физик, Укладка, Номер отделения)
    """
    doctor = '🧑‍⚕ —'
    physicist = '☢ —'
    laying = '—'
    office = '0'

    if not note:
        return doctor, physicist, laying, office

    try:
        # Нормализация разделителей
        clean_note = note.replace('\\', '/').replace('//', '/')
        note_list = [p.strip() for p in clean_note.split('/')]

        if len(note_list) < 2:
            return doctor, physicist, laying, office

        # 1. Идентификация врача
        doctor_raw = del_initials(note_list[0])
        doctor_cap = doctor_raw.capitalize()
        
        # Поиск по словарям с учетом опечаток
        all_doctors = list(first_ro_dict.keys()) + list(second_ro_dict.keys())
        for key in all_doctors:
            if key == 'Врач': continue
            distance = levenshtein_distance(doctor_cap, key)
            if distance <= 2:
                doctor_raw = key
                break

        # 2. Идентификация физика и укладки
        phys_part = note_list[1]
        if '\n' in phys_part:
            phys_lines = phys_part.split('\n')
            physicist_raw = del_initials(phys_lines[0].strip())
            laying = phys_lines[1].strip().capitalize()
        else:
            physicist_raw = del_initials(phys_part)
            laying = '—'

        physicist_cap = physicist_raw.capitalize()
        for key in physicist_dict:
            if key == 'Физик': continue
            distance = levenshtein_distance(physicist_cap, key)
            if distance <= 2:
                physicist_raw = key
                break

        # Применение эмодзи и определение отделения
        physicist_cap = physicist_raw.capitalize()
        if physicist_cap in physicist_dict:
            physicist = physicist_dict[physicist_cap]
        else:
            physicist = "{} {}".format(physicist_dict.get('Физик', '☢'), physicist_cap)

        doctor_cap = doctor_raw.capitalize()
        if doctor_cap in first_ro_dict:
            doctor = first_ro_dict[doctor_cap]
            office = '1'
        elif doctor_cap in second_ro_dict:
            doctor = second_ro_dict[doctor_cap]
            office = '2'
        else:
            doctor = "{} {}".format(first_ro_dict.get('Врач', '🧑‍⚕'), doctor_cap)
            office = '0'

    except Exception as e:
        logger.error("[Identification] Ошибка при парсинге заметки '{}': {}".format(note, e))

    return doctor, physicist, laying, office