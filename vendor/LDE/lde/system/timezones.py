"""Часовые пояса: справочник зон, карта мира и применение пояса к системе.

Модуль не рисует интерфейс — он только данные и вычисления, поэтому его
одинаково используют мастер первого запуска, панель и тесты.

Источники (все локальные, сеть не нужна):

* ``lde/data/zones.json`` — зоны из системного ``zone.tab`` (tzdata):
  ISO-код страны, координаты, город, комментарий, группа по региону;
* ``lde/data/world.json`` — упрощённые границы стран (Natural Earth 110m,
  public domain), собранные ``tools/build_world_data.py``.

Названия городов переводятся встроенным словарём, но неизвестный город
всегда остаётся как в tzdata — никаких выдуманных имён.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import pathlib
import subprocess
import zoneinfo

DATA_DIR = pathlib.Path(__file__).resolve().parent.parent / "data"

# Континенты/регионы в порядке показа, с русскими названиями.
REGIONS = (
    ("Europe", "Европа"),
    ("Asia", "Азия"),
    ("Africa", "Африка"),
    ("America", "Америка"),
    ("Australia", "Австралия и Океания"),
    ("Pacific", "Австралия и Океания"),
    ("Antarctica", "Антарктика"),
    ("Arctic", "Арктика"),
    ("Indian", "Индийский океан"),
)

COUNTRY_NAMES = {
    "AD": "Андорра", "AE": "ОАЭ", "AF": "Афганистан", "AG": "Антигуа и Барбуда",
    "AL": "Албания", "AM": "Армения", "AO": "Ангола", "AR": "Аргентина",
    "AT": "Австрия", "AU": "Австралия", "AZ": "Азербайджан", "BA": "Босния",
    "BB": "Барбадос", "BD": "Бангладеш", "BE": "Бельгия", "BF": "Буркина-Фасо",
    "BG": "Болгария", "BH": "Бахрейн", "BI": "Бурунди", "BJ": "Бенин",
    "BO": "Боливия", "BR": "Бразилия", "BS": "Багамы", "BT": "Бутан",
    "BW": "Ботсвана", "BY": "Беларусь", "BZ": "Белиз", "CA": "Канада",
    "CD": "Конго (Киншаса)", "CF": "ЦАР", "CG": "Конго (Браззавиль)",
    "CH": "Швейцария", "CI": "Кот-д’Ивуар", "CL": "Чили", "CM": "Камерун",
    "CN": "Китай", "CO": "Колумбия", "CR": "Коста-Рика", "CU": "Куба",
    "CV": "Кабо-Верде", "CY": "Кипр", "CZ": "Чехия", "DE": "Германия",
    "DJ": "Джибути", "DK": "Дания", "DM": "Доминика", "DO": "Доминикана",
    "DZ": "Алжир", "EC": "Эквадор", "EE": "Эстония", "EG": "Египет",
    "ER": "Эритрея", "ES": "Испания", "ET": "Эфиопия", "FI": "Финляндия",
    "FJ": "Фиджи", "FK": "Фолкленды", "FM": "Микронезия", "FO": "Фареры",
    "FR": "Франция", "GA": "Габон", "GB": "Великобритания", "GD": "Гренада",
    "GE": "Грузия", "GF": "Французская Гвиана", "GH": "Гана", "GL": "Гренландия",
    "GM": "Гамбия", "GN": "Гвинея", "GP": "Гваделупа", "GQ": "Экваториальная Гвинея",
    "GR": "Греция", "GT": "Гватемала", "GW": "Гвинея-Бисау", "GY": "Гайана",
    "HK": "Гонконг", "HN": "Гондурас", "HR": "Хорватия", "HT": "Гаити",
    "HU": "Венгрия", "ID": "Индонезия", "IE": "Ирландия", "IL": "Израиль",
    "IN": "Индия", "IQ": "Ирак", "IR": "Иран", "IS": "Исландия",
    "IT": "Италия", "JM": "Ямайка", "JO": "Иордания", "JP": "Япония",
    "KE": "Кения", "KG": "Кыргызстан", "KH": "Камбоджа", "KM": "Коморы",
    "KP": "КНДР", "KR": "Южная Корея", "KW": "Кувейт", "KY": "Кайманы",
    "KZ": "Казахстан", "LA": "Лаос", "LB": "Ливан", "LC": "Сент-Люсия",
    "LK": "Шри-Ланка", "LR": "Либерия", "LS": "Лесото", "LT": "Литва",
    "LU": "Люксембург", "LV": "Латвия", "LY": "Ливия", "MA": "Марокко",
    "MD": "Молдова", "ME": "Черногория", "MG": "Мадагаскар", "MK": "Северная Македония",
    "ML": "Мали", "MM": "Мьянма", "MN": "Монголия", "MQ": "Мартиника",
    "MR": "Мавритания", "MT": "Мальта", "MU": "Маврикий", "MV": "Мальдивы",
    "MW": "Малави", "MX": "Мексика", "MY": "Малайзия", "MZ": "Мозамбик",
    "NA": "Намибия", "NC": "Новая Каледония", "NE": "Нигер", "NG": "Нигерия",
    "NI": "Никарагуа", "NL": "Нидерланды", "NO": "Норвегия", "NP": "Непал",
    "NZ": "Новая Зеландия", "OM": "Оман", "PA": "Панама", "PE": "Перу",
    "PF": "Французская Полинезия", "PG": "Папуа — Новая Гвинея", "PH": "Филиппины",
    "PK": "Пакистан", "PL": "Польша", "PM": "Сен-Пьер и Микелон", "PR": "Пуэрто-Рико",
    "PS": "Палестина", "PT": "Португалия", "PY": "Парагвай", "QA": "Катар",
    "RE": "Реюньон", "RO": "Румыния", "RS": "Сербия", "RU": "Россия",
    "RW": "Руанда", "SA": "Саудовская Аравия", "SB": "Соломоновы о-ва",
    "SC": "Сейшелы", "SD": "Судан", "SE": "Швеция", "SG": "Сингапур",
    "SI": "Словения", "SK": "Словакия", "SL": "Сьерра-Леоне", "SN": "Сенегал",
    "SO": "Сомали", "SR": "Суринам", "SS": "Южный Судан", "ST": "Сан-Томе",
    "SV": "Сальвадор", "SY": "Сирия", "SZ": "Эсватини", "TD": "Чад",
    "TG": "Того", "TH": "Таиланд", "TJ": "Таджикистан", "TL": "Восточный Тимор",
    "TM": "Туркменистан", "TN": "Тунис", "TO": "Тонга", "TR": "Турция",
    "TT": "Тринидад и Тобаго", "TW": "Тайвань", "TZ": "Танзания",
    "UA": "Украина", "UG": "Уганда", "US": "США", "UY": "Уругвай",
    "UZ": "Узбекистан", "VE": "Венесуэла", "VG": "Британские Виргинские о-ва",
    "VN": "Вьетнам", "VU": "Вануату", "WF": "Уоллис и Футуна", "YE": "Йемен",
    "YT": "Майотта", "ZA": "ЮАР", "ZM": "Замбия", "ZW": "Зимбабве",
    # Коды, которые есть в границах Natural Earth, но не в zone.tab:
    "EH": "Западная Сахара", "XK": "Косово", "TF": "Французские южные территории",
    "AI": "Ангилья",
    "AQ": "Антарктика",
    "AS": "Американское Самоа",
    "AW": "Аруба",
    "AX": "Аландские острова",
    "BL": "Сен-Бартелеми",
    "BM": "Бермуды",
    "BN": "Бруней",
    "BQ": "Карибские Нидерланды",
    "CC": "Кокосовые острова",
    "CK": "Острова Кука",
    "CW": "Кюрасао",
    "CX": "Остров Рождества",
    "GG": "Гернси",
    "GI": "Гибралтар",
    "GS": "Южная Георгия",
    "GU": "Гуам",
    "IM": "Остров Мэн",
    "IO": "Британские территории в Индийском океане",
    "JE": "Джерси",
    "KI": "Кирибати",
    "KN": "Сент-Китс и Невис",
    "LI": "Лихтенштейн",
    "MC": "Монако",
    "MF": "Сен-Мартен",
    "MH": "Маршалловы Острова",
    "MO": "Макао",
    "MP": "Марианские острова",
    "MS": "Монтсеррат",
    "NF": "Остров Норфолк",
    "NR": "Науру",
    "NU": "Ниуэ",
    "PN": "Питкэрн",
    "PW": "Палау",
    "SH": "Остров Святой Елены",
    "SJ": "Шпицберген и Ян-Майен",
    "SM": "Сан-Марино",
    "SX": "Синт-Мартен",
    "TC": "Тёркс и Кайкос",
    "TK": "Токелау",
    "TV": "Тувалу",
    "UM": "Внешние малые острова США",
    "VA": "Ватикан",
    "VC": "Сент-Винсент и Гренадины",
    "VI": "Виргинские острова США",
    "WS": "Самоа",
}

CITY_NAMES = {
    "Moscow": "Москва", "Kaliningrad": "Калининград", "Samara": "Самара",
    "Yekaterinburg": "Екатеринбург", "Omsk": "Омск", "Novosibirsk": "Новосибирск",
    "Barnaul": "Барнаул", "Tomsk": "Томск", "Novokuznetsk": "Новокузнецк",
    "Krasnoyarsk": "Красноярск", "Irkutsk": "Иркутск", "Chita": "Чита",
    "Yakutsk": "Якутск", "Khandyga": "Хандыга", "Vladivostok": "Владивосток",
    "Ust-Nera": "Усть-Нера", "Magadan": "Магадан", "Sakhalin": "Сахалин",
    "Srednekolymsk": "Среднеколымск", "Kamchatka": "Камчатка", "Anadyr": "Анадырь",
    "Simferopol": "Симферополь", "Kirov": "Киров", "Ulyanovsk": "Ульяновск",
    "Astrakhan": "Астрахань", "Saratov": "Саратов", "Volgograd": "Волгоград",
    "Kiev": "Киев", "Uzhgorod": "Ужгород", "Zaporozhye": "Запорожье",
    "Minsk": "Минск", "Almaty": "Алматы", "Qostanay": "Костанай",
    "Qyzylorda": "Кызылорда", "Aqtobe": "Актобе", "Atyrau": "Атырау",
    "Tashkent": "Ташкент", "Samarkand": "Самарканд", "Bishkek": "Бишкек",
    "Dushanbe": "Душанбе", "Ashgabat": "Ашхабад", "Baku": "Баку",
    "Tbilisi": "Тбилиси", "Yerevan": "Ереван", "Tokyo": "Токио",
    "Seoul": "Сеул", "Shanghai": "Шанхай", "Chongqing": "Чунцин",
    "Urumqi": "Урумчи", "Hong_Kong": "Гонконг", "Taipei": "Тайбэй",
    "Singapore": "Сингапур", "Bangkok": "Бангкок", "Jakarta": "Джакарта",
    "Manila": "Манила", "Kolkata": "Калькутта", "Karachi": "Каракачи",
    "Dhaka": "Дакка", "Kathmandu": "Катманду", "Dubai": "Дубай",
    "Tehran": "Тегеран", "Baghdad": "Багдад", "Riyadh": "Эр-Рияд",
    "Jerusalem": "Иерусалим", "Istanbul": "Стамбул", "Athens": "Афины",
    "Sofia": "София", "Bucharest": "Бухарест", "Belgrade": "Белград",
    "Zagreb": "Загреб", "Sarajevo": "Сараево", "Ljubljana": "Любляна",
    "Prague": "Прага", "Bratislava": "Братислава", "Warsaw": "Варшава",
    "Berlin": "Берлин", "Vienna": "Вена", "Budapest": "Будапешт",
    "Amsterdam": "Амстердам", "Brussels": "Брюссель", "Paris": "Париж",
    "Madrid": "Мадрид", "Lisbon": "Лиссабон", "Rome": "Рим",
    "Zurich": "Цюрих", "Stockholm": "Стокгольм", "Oslo": "Осло",
    "Copenhagen": "Копенгаген", "Helsinki": "Хельсинки", "Tallinn": "Таллин",
    "Riga": "Рига", "Vilnius": "Вильнюс", "London": "Лондон",
    "Dublin": "Дублин", "Reykjavik": "Рейкьявик", "Cairo": "Каир",
    "Lagos": "Лагос", "Nairobi": "Найроби", "Johannesburg": "Йоханнесбург",
    "Cape_Town": "Кейптаун", "Casablanca": "Касабланка", "Algiers": "Алжир",
    "Tunis": "Тунис", "Accra": "Аккра", "Dakar": "Дакар", "Addis_Ababa": "Аддис-Абеба",
    "Khartoum": "Хартум", "New_York": "Нью-Йорк", "Chicago": "Чикаго",
    "Denver": "Денвер", "Los_Angeles": "Лос-Анджелес", "Anchorage": "Анкоридж",
    "Phoenix": "Финикс", "Toronto": "Торонто", "Vancouver": "Ванкувер",
    "Montreal": "Монреаль", "Mexico_City": "Мехико", "Havana": "Гавана",
    "Bogota": "Богота", "Lima": "Лима", "Santiago": "Сантьяго",
    "Sao_Paulo": "Сан-Паулу", "Buenos_Aires": "Буэнос-Айрес",
    "Caracas": "Каракас", "La_Paz": "Ла-Пас", "Asuncion": "Асунсьон",
    "Montevideo": "Монтевидео", "Sydney": "Сидней", "Melbourne": "Мельбурн",
    "Brisbane": "Брисбен", "Perth": "Перт", "Adelaide": "Аделаида",
    "Hobart": "Хобарт", "Darwin": "Дарвин", "Auckland": "Окленд",
    "Wellington": "Веллингтон", "Honolulu": "Гонолулу", "Suva": "Сува",
    "UTC": "Всемирное время (UTC)",
    "Andorra": "Андорра-ла-Велья",
    "Kabul": "Кабул",
    "Antigua": "Антигуа",
    "Anguilla": "Ангилья",
    "Tirane": "Тирана",
    "Luanda": "Луанда",
    "Casey": "Кейси",
    "Davis": "Дейвис",
    "DumontDUrville": "Дюмон-д’Юрвиль",
    "Mawson": "Моусон",
    "McMurdo": "Мак-Мердо",
    "Palmer": "Палмер",
    "Rothera": "Ротера",
    "Syowa": "Сёва",
    "Troll": "Тролль",
    "Vostok": "Восток",
    "Buenos Aires": "Буэнос-Айрес",
    "Catamarca": "Катамарка",
    "Cordoba": "Кордова",
    "Jujuy": "Жужуй",
    "La Rioja": "Ла-Риоха",
    "Mendoza": "Мендоса",
    "Rio Gallegos": "Рио-Гальегос",
    "Salta": "Сальта",
    "San Juan": "Сан-Хуан",
    "San Luis": "Сан-Луис",
    "Tucuman": "Тукуман",
    "Ushuaia": "Ушуая",
    "Pago Pago": "Паго-Паго",
    "Macquarie": "Маккуори",
    "Broken Hill": "Брокен-Хилл",
    "Eucla": "Юкла",
    "Lindeman": "Линдеман",
    "Lord Howe": "Лорд-Хау",
    "Aruba": "Аруба",
    "Mariehamn": "Мариехамн",
    "Barbados": "Барбадос",
    "Ouagadougou": "Уагадугу",
    "Bahrain": "Бахрейн",
    "Bujumbura": "Бужумбура",
    "Porto-Novo": "Порто-Ново",
    "St Barthelemy": "Сен-Бартелеми",
    "Bermuda": "Бермуды",
    "Brunei": "Бруней",
    "La Paz": "Ла-Пас",
    "Kralendijk": "Кралендейк",
    "Araguaina": "Арагуаина",
    "Bahia": "Баия",
    "Belem": "Белен",
    "Boa Vista": "Боа-Виста",
    "Campo Grande": "Кампу-Гранди",
    "Cuiaba": "Куяба",
    "Eirunepe": "Эйрунепе",
    "Fortaleza": "Форталеза",
    "Maceio": "Масейо",
    "Manaus": "Манаус",
    "Noronha": "Норонья",
    "Porto Velho": "Порту-Велью",
    "Recife": "Ресифи",
    "Rio Branco": "Риу-Бранку",
    "Santarem": "Сантарен",
    "Sao Paulo": "Сан-Паулу",
    "Nassau": "Нассау",
    "Thimphu": "Тхимпху",
    "Gaborone": "Габороне",
    "Belize": "Белиз",
    "Atikokan": "Атикокан",
    "Blanc-Sablon": "Блан-Саблон",
    "Cambridge Bay": "Кембридж-Бей",
    "Creston": "Крестон",
    "Dawson": "Доусон",
    "Dawson Creek": "Доусон-Крик",
    "Edmonton": "Эдмонтон",
    "Fort Nelson": "Форт-Нельсон",
    "Glace Bay": "Глейс-Бей",
    "Goose Bay": "Гус-Бей",
    "Halifax": "Галифакс",
    "Inuvik": "Инувик",
    "Iqaluit": "Икалуит",
    "Moncton": "Монктон",
    "Easter": "Истер",
    "Efate": "Эфате",
    "El Aaiun": "Эль-Аюн",
    "El Salvador": "Эль-Сальвадор",
    "Fakaofo": "Факаофо",
    "Famagusta": "Фамагуста",
    "Faroe": "Фареры",
    "Fiji": "Фиджи",
    "Freetown": "Фритаун",
    "Funafuti": "Фунафути",
    "Galapagos": "Галапагос",
    "Gambier": "Гамбье",
    "Gaza": "Газа",
    "Gibraltar": "Гибралтар",
    "Grand Turk": "Гранд-Тёрк",
    "Grenada": "Гренада",
    "Guadalcanal": "Гуадалканал",
    "Guadeloupe": "Гваделупа",
    "Guam": "Гуам",
    "Guatemala": "Гватемала",
    "Guayaquil": "Гуаякиль",
    "Guernsey": "Гернси",
    "Guyana": "Гайана",
    "Harare": "Хараре",
    "Hebron": "Хеврон",
    "Hermosillo": "Эрмосильо",
    "Ho Chi Minh": "Хошимин",
    "Hong Kong": "Гонконг",
    "Hovd": "Ховд",
    "Indianapolis": "Индианаполис",
    "Isle of Man": "Остров Мэн",
    "Jamaica": "Ямайка",
    "Jayapura": "Джаяпура",
    "Jersey": "Джерси",
    "Juba": "Джуба",
    "Juneau": "Джуно",
    "Kampala": "Кампала",
    "Kanton": "Кантон",
    "Kerguelen": "Кергелен",
    "Kigali": "Кигали",
    "Kinshasa": "Киншаса",
    "Kiritimati": "Киритимати",
    "Knox": "Нокс",
    "Kosrae": "Косрае",
    "Kuala Lumpur": "Куала-Лумпур",
    "Kuching": "Кучинг",
    "Kuwait": "Кувейт",
    "Kwajalein": "Кваджалейн",
    "Kyiv": "Киев",
    "Libreville": "Либревиль",
    "Lome": "Ломе",
    "Longyearbyen": "Лонгйир",
    "Los Angeles": "Лос-Анджелес",
    "Louisville": "Луисвилл",
    "Lower Princes": "Лоуэр-Принсес",
    "Lubumbashi": "Лубумбаши",
    "Lusaka": "Лусака",
    "Luxembourg": "Люксембург",
    "Macau": "Макао",
    "Madeira": "Мадейра",
    "Mahe": "Маэ",
    "Majuro": "Маджуро",
    "Makassar": "Макассар",
    "Malabo": "Малабо",
    "Maldives": "Мальдивы",
    "Malta": "Мальта",
    "Managua": "Манагуа",
    "Maputo": "Мапуту",
    "Marengo": "Маренго",
    "Marigot": "Мариго",
    "Marquesas": "Маркизские острова",
    "Martinique": "Мартиника",
    "Maseru": "Масеру",
    "Matamoros": "Матаморос",
    "Mauritius": "Маврикий",
    "Mayotte": "Майотта",
    "Mazatlan": "Масатлан",
    "Mbabane": "Мбабане",
    "Menominee": "Меномини",
    "Merida": "Мерида",
    "Metlakatla": "Метлакатла",
    "Mexico City": "Мехико",
    "Midway": "Мидуэй",
    "Miquelon": "Микелон",
    "Mogadishu": "Могадишо",
    "Monaco": "Монако",
    "Monrovia": "Монровия",
    "Monterrey": "Монтеррей",
    "Monticello": "Монтиселло",
    "Montserrat": "Монтсеррат",
    "Muscat": "Маскат",
    "Nauru": "Науру",
    "Ndjamena": "Нджамена",
    "New Salem": "Нью-Сейлем",
    "New York": "Нью-Йорк",
    "Niamey": "Ниамей",
    "Nicosia": "Никосия",
    "Niue": "Ниуэ",
    "Nome": "Ном",
    "Norfolk": "Норфолк",
    "Nouakchott": "Нуакшот",
    "Noumea": "Нумеа",
    "Nuuk": "Нуук",
    "Ojinaga": "Охинага",
    "Oral": "Уральск",
    "Palau": "Палау",
    "Panama": "Панама",
    "Paramaribo": "Парамарибо",
    "Petersburg": "Питерсберг",
    "Phnom Penh": "Пномпень",
    "Pitcairn": "Питкэрн",
    "Podgorica": "Подгорица",
    "Pohnpei": "Понпеи",
    "Pontianak": "Понтианак",
    "Port Moresby": "Порт-Морсби",
    "Port of Spain": "Порт-оф-Спейн",
    "Port-au-Prince": "Порт-о-Пренс",
    "Puerto Rico": "Пуэрто-Рико",
    "Punta Arenas": "Пунта-Аренас",
    "Pyongyang": "Пхеньян",
    "Qatar": "Катар",
    "Rankin Inlet": "Ранкин-Инлет",
    "Rarotonga": "Раротонга",
    "Regina": "Реджайна",
    "Resolute": "Резольют",
    "Reunion": "Реюньон",
    "Saipan": "Сайпан",
    "San Marino": "Сан-Марино",
    "Santo Domingo": "Санто-Доминго",
    "Sao Tome": "Сан-Томе",
    "Scoresbysund": "Скорсбисунн",
    "Sitka": "Ситка",
    "Skopje": "Скопье",
    "South Georgia": "Южная Георгия",
    "St Helena": "Остров Святой Елены",
    "St Johns": "Сент-Джонс",
    "St Kitts": "Сент-Китс",
    "St Lucia": "Сент-Люсия",
    "St Thomas": "Сент-Томас",
    "St Vincent": "Сент-Винсент",
    "Stanley": "Стэнли",
    "Swift Current": "Свифт-Каррент",
    "Tahiti": "Таити",
    "Tarawa": "Тарава",
    "Tegucigalpa": "Тегусигальпа",
    "Tell City": "Телл-Сити",
    "Thule": "Туле",
    "Tijuana": "Тихуана",
    "Tongatapu": "Тонгатапу",
    "Tortola": "Тортола",
    "Tripoli": "Триполи",
    "Ulaanbaatar": "Улан-Батор",
    "Vaduz": "Вадуц",
    "Vatican": "Ватикан",
    "Vevay": "Веве",
    "Vientiane": "Вьентьян",
    "Vincennes": "Винсеннес",
    "Wake": "Уэйк",
    "Wallis": "Уоллис",
    "Whitehorse": "Уайтхорс",
    "Winamac": "Уинамак",
    "Windhoek": "Виндхук",
    "Winnipeg": "Виннипег",
    "Yakutat": "Якутат",
    "Yangon": "Янгон",
    "Abidjan": "Абиджан",
    "Adak": "Адак",
    "Addis Ababa": "Аддис-Абеба",
    "Aden": "Аден",
    "Amman": "Амман",
    "Antananarivo": "Антананариву",
    "Apia": "Апиа",
    "Aqtau": "Актау",
    "Asmara": "Асмэра",
    "Azores": "Азорские острова",
    "Bahia Banderas": "Баия-де-Бандерас",
    "Bamako": "Бамако",
    "Bangui": "Банги",
    "Banjul": "Банжул",
    "Beirut": "Бейрут",
    "Beulah": "Бьюла",
    "Bissau": "Бисау",
    "Blantyre": "Блантайр",
    "Boise": "Бойсе",
    "Bougainville": "Бугенвиль",
    "Brazzaville": "Браззавиль",
    "Busingen": "Бюзинген",
    "Canary": "Канары",
    "Cancun": "Канкун",
    "Cape Verde": "Кабо-Верде",
    "Cayenne": "Кайенна",
    "Cayman": "Каймановы острова",
    "Center": "Сентер",
    "Ceuta": "Сеута",
    "Chagos": "Чагос",
    "Chatham": "Чатем",
    "Chihuahua": "Чиуауа",
    "Chisinau": "Кишинёв",
    "Christmas": "Остров Рождества",
    "Chuuk": "Чуук",
    "Ciudad Juarez": "Сьюдад-Хуарес",
    "Cocos": "Кокосовые острова",
    "Colombo": "Коломбо",
    "Comoro": "Коморы",
    "Conakry": "Конакри",
    "Costa Rica": "Коста-Рика",
    "Coyhaique": "Койайке",
    "Curacao": "Кюрасао",
    "Damascus": "Дамаск",
    "Danmarkshavn": "Данмарксхавн",
    "Dar es Salaam": "Дар-эс-Салам",
    "Detroit": "Детройт",
    "Dili": "Дили",
    "Djibouti": "Джибути",
    "Dominica": "Доминика",
    "Douala": "Дуала",
}

# Города, чьи часовые пояса не путать с другими: подсказка в списке.
_ABBREVIATIONS = {
    "UTC": "UTC", "GMT": "GMT",
}


def human_city(name: str) -> str:
    return CITY_NAMES.get(name, name.replace("_", " "))


def human_country(code: str) -> str:
    return COUNTRY_NAMES.get(code, code)


# --- данные ---------------------------------------------------------------
def _load(name: str) -> dict:
    path = DATA_DIR / name
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class Zone:
    """Одна запись справочника (зона tzdata)."""

    __slots__ = ("zone", "cc", "region", "lat", "lon", "city", "comment")

    def __init__(self, zone, cc, region, lat, lon, city, comment=""):
        self.zone = zone
        self.cc = cc
        self.region = region
        self.lat = lat
        self.lon = lon
        self.city = city
        self.comment = comment

    def label(self) -> str:
        """Подпись для списка: «Москва · Россия»."""
        return f"{human_city(self.city)} · {human_country(self.cc)}"

    def search_text(self) -> str:
        from lde.i18n import city_name, country_name

        return " ".join((self.zone, self.city, human_city(self.city),
                         city_name(self), self.cc, human_country(self.cc),
                         country_name(self.cc), self.comment)).lower()

    def __repr__(self):  # pragma: no cover
        return f"Zone({self.zone!r})"


class ZoneIndex:
    """Справочник зон + необязательная карта мира из data/."""

    def __init__(self, zones=None, world=None):
        self.zones: list[Zone] = zones if zones is not None else self._load_zones()
        self._by_zone = {zone.zone: zone for zone in self.zones}
        self._world = world
        self._world_loaded = world is not None

    # --- данные ---------------------------------------------------------
    @staticmethod
    def _load_zones() -> list[Zone]:
        payload = _load("zones.json")
        return [Zone(**row) for row in payload["zones"]]

    @property
    def world(self) -> dict:
        """Границы стран: {код: [плоские списки lon,lat…]} (ленивая загрузка)."""
        if not self._world_loaded:
            self._world = _load("world.json")
            self._world_loaded = True
        return self._world

    def country_rings(self, code: str):
        return self.world["countries"].get(code, [])

    # --- выборка --------------------------------------------------------
    def get(self, zone: str) -> Zone | None:
        return self._by_zone.get(zone)

    def search(self, query: str, limit: int = 60) -> list[Zone]:
        text = (query or "").strip().lower()
        if not text:
            return list(self.zones[:limit])
        scored = []
        for zone in self.zones:
            haystack = zone.search_text()
            if zone.zone.lower() == text:
                score = 100
            elif zone.city.lower().startswith(text):
                score = 90
            elif human_city(zone.city).lower().startswith(text):
                score = 88
            elif text in haystack:
                score = 50
            else:
                continue
            scored.append((score, zone.zone))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [self._by_zone[name] for _score, name in scored[:limit]]

    def by_country(self, code: str) -> list[Zone]:
        """Зоны страны в порядке ``zone.tab`` (сортировка tzdata)."""
        return [zone for zone in self.zones if zone.cc == code]

    def countries(self) -> list[tuple[str, int]]:
        """(код, число зон) в алфавитном порядке русских названий."""
        counts: dict[str, int] = {}
        for zone in self.zones:
            counts[zone.cc] = counts.get(zone.cc, 0) + 1
        return sorted(counts.items(), key=lambda item: human_country(item[0]))

    def region_groups(self) -> list[tuple[str, list[str]]]:
        """Страны, сгруппированные по континенту: [(«Европа», [коды…]), …]."""
        by_region: dict[str, set[str]] = {}
        for zone in self.zones:
            by_region.setdefault(zone.region, set()).add(zone.cc)
        order = {}
        for index, (key, label) in enumerate(REGIONS):
            order.setdefault(label, index)
        groups: dict[str, set[str]] = {}
        for region, codes in by_region.items():
            label = dict(REGIONS).get(region.split("/")[0], "Другие")
            groups.setdefault(label, set()).update(codes)
        result = []
        for label, codes in sorted(groups.items(),
                                   key=lambda item: order.get(item[0], 99)):
            result.append((label, sorted(codes, key=human_country)))
        return result

    def country_at(self, lon: float, lat: float,
                   tolerance: float = 0.55) -> str | None:
        """Код страны под точкой карты.

        Сначала — строгое попадание в контур (мелкие страны вроде Люксембурга
        не должны «прилипать» к соседям), затем — ближайшая граница в пределах
        допуска, чтобы острова и микрогосударства всё-таки выбирались мышью.
        """
        countries = self.world["countries"]
        for code, rings in countries.items():
            for ring in rings:
                if _point_in_ring(lon, lat, ring, 0.0):
                    return code
        best, best_dist = None, tolerance
        for code, rings in countries.items():
            for ring in rings:
                count = len(ring) // 2
                for i in range(count):
                    j = (i + 1) % count
                    dist = _segment_distance(lon, lat, ring[i * 2], ring[i * 2 + 1],
                                             ring[j * 2], ring[j * 2 + 1])
                    if dist < best_dist:
                        best, best_dist = code, dist
        return best

    def nearest(self, lon: float, lat: float) -> Zone | None:
        """Ближайшая по сфере зона — запасной вариант для клика по океану."""
        best, best_dist = None, 1e9
        coslat = math.cos(math.radians(lat)) or 0.01
        for zone in self.zones:
            dlon = abs(zone.lon - lon)
            dlon = min(dlon, 360 - dlon) * coslat
            dist = (dlon * dlon + (zone.lat - lat) ** 2) ** 0.5
            if dist < best_dist:
                best, best_dist = zone, dist
        return best


def _point_in_ring(lon: float, lat: float, ring, tolerance: float = 0.9) -> bool:
    """Точка внутри контура (ray casting) либо у самой границы."""
    count = len(ring) // 2
    if count < 3:
        return False
    x, y = lon, lat
    inside = False
    j = count - 1
    for i in range(count):
        xi, yi = ring[i * 2], ring[i * 2 + 1]
        xj, yj = ring[j * 2], ring[j * 2 + 1]
        if (yi > y) != (yj > y):
            x_cross = xi + (y - yi) * (xj - xi) / ((yj - yi) or 1e-9)
            if x < x_cross:
                inside = not inside
        j = i
    if inside:
        return True
    # Допуск: мелкие страны и острова на карте размером в пиксель иначе
    # невозможно выбрать мышью.
    if tolerance > 0:
        for i in range(count):
            xi, yi = ring[i * 2], ring[i * 2 + 1]
            j = (i + 1) % count
            xj, yj = ring[j * 2], ring[j * 2 + 1]
            if _segment_distance(x, y, xi, yi, xj, yj) <= tolerance:
                return True
    return False


def _segment_distance(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    length = dx * dx + dy * dy
    if length <= 1e-12:
        return ((px - x0) ** 2 + (py - y0) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / length))
    qx, qy = x0 + t * dx, y0 + t * dy
    return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5


# --- время ----------------------------------------------------------------
def zone_time(zone: str, now: _dt.datetime | None = None) -> _dt.datetime | None:
    """Местное время в зоне (None, если зона неизвестна)."""
    try:
        tz = zoneinfo.ZoneInfo(zone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return None
    moment = now or _dt.datetime.now(_dt.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(tz)


def utc_offset_text(zone: str, now: _dt.datetime | None = None) -> str:
    """«UTC+03:00» — реальное смещение с учётом летнего времени."""
    local = zone_time(zone, now)
    if local is None:
        return "UTC?"
    delta = local.utcoffset() or _dt.timedelta(0)
    total = int(delta.total_seconds())
    sign = "+" if total >= 0 else "−"
    hours, minutes = divmod(abs(total) // 60, 60)
    if minutes:
        return f"UTC{sign}{hours:02d}:{minutes:02d}"
    return f"UTC{sign}{hours:02d}"


def abbreviation(zone: str, now: _dt.datetime | None = None) -> str:
    local = zone_time(zone, now)
    if local is None:
        return ""
    return local.tzname() or ""


# --- солнце ---------------------------------------------------------------
def subsolar_point(now: _dt.datetime | None = None) -> tuple[float, float]:
    """Точка на Земле, где Солнце в зените: (lon, lat)."""
    moment = now or _dt.datetime.now(_dt.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    moment = moment.astimezone(_dt.timezone.utc)
    day = moment.timetuple().tm_yday
    fraction = (moment.hour * 3600 + moment.minute * 60 + moment.second) / 86400
    declination = -23.44 * math.cos(math.radians(360 * (day + 10) / 365.24))
    lon = 180 - fraction * 360
    lon = ((lon + 180) % 360) - 180
    return lon, declination


def _solar_elevation(lon, lat, sun_lon, sun_lat) -> float:
    """Высота Солнца над горизонтом в точке, градусы (упрощённо)."""
    phi = math.radians(lat)
    delta = math.radians(sun_lat)
    hour_angle = math.radians(lon - sun_lon)
    cos_zenith = (math.sin(phi) * math.sin(delta)
                  + math.cos(phi) * math.cos(delta) * math.cos(hour_angle))
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    return 90 - math.degrees(math.acos(cos_zenith))


def is_daylight(lon, lat, now: _dt.datetime | None = None,
               horizon: float = -1.0) -> bool:
    sun_lon, sun_lat = subsolar_point(now)
    return _solar_elevation(lon, lat, sun_lon, sun_lat) > horizon


def terminator_lons(now: _dt.datetime | None = None,
                    step: float = 4.0) -> list[tuple[float, float]]:
    """Линия терминатора: точки, где Солнце на горизонте, по широте."""
    sun_lon, sun_lat = subsolar_point(now)
    result = []
    lat = -80.0
    while lat <= 80.0:
        phi = math.radians(lat)
        delta = math.radians(sun_lat)
        denom = math.cos(phi) * math.cos(delta)
        if abs(denom) < 1e-6:
            lat += step
            continue
        cos_h = -math.sin(phi) * math.sin(delta) / denom
        if -1 <= cos_h <= 1:
            hour_angle = math.degrees(math.acos(cos_h))
            result.append(((sun_lon + hour_angle + 180) % 360 - 180, lat))
        lat += step
    return result


# --- применение -----------------------------------------------------------
def _candidate_files() -> list[pathlib.Path]:
    return [pathlib.Path("/etc/timezone"), pathlib.Path("/etc/TZ")]


def system_timezone() -> tuple[str, str]:
    """Текущий пояс системы и как он определён: (зона, источник).

    Источник — «env» (переменная TZ), ``/etc/timezone`` или ``localtime``.
    Знание источника важно: только файл ``/etc/localtime`` влияет на все
    процессы в системе, TZ — лишь на текущий сеанс.
    """
    env = os.environ.get("TZ", "").strip()
    if env:
        return env, "env"
    for path in _candidate_files():
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text, str(path)
    try:
        target = os.readlink("/etc/localtime")
        marker = "zoneinfo/"
        if marker in target:
            return target.split(marker, 1)[1], "/etc/localtime"
    except OSError:
        pass
    return "", "unknown"


def can_apply_system_timezone() -> tuple[bool, str]:
    """Можно ли применить пояс ко всей системе (root или doas/sudo)."""
    if os.geteuid() == 0:
        return True, ""
    for tool in ("doas", "sudo"):
        if _which(tool):
            return True, ""
    return False, "нужен root или doas/sudo: пояс сохранится только для LDE"


def set_system_timezone(zone: str, runner=None) -> tuple[bool, str]:
    """Пытается применить пояс ко всей системе.

    Порядок: root → симлинк ``/etc/localtime`` (и запись ``/etc/timezone``);
    иначе doas/sudo с тем же действием; иначе — объяснение, что нужен root.
    Возвращает (успех, сообщение).
    """
    if not validate_zone(zone):
        return False, f"неизвестный часовой пояс: {zone}"
    handler = runner or subprocess.run
    link = f"ln -sf /usr/share/zoneinfo/{zone} /etc/localtime && echo {zone} > /etc/timezone"
    if os.geteuid() == 0:
        try:
            handler(["sh", "-c", link], check=False, timeout=10)
            return True, "Пояс применён ко всей системе"
        except Exception as error:  # noqa: BLE001
            return False, f"не удалось записать /etc/localtime: {error}"
    for tool in ("doas", "sudo"):
        if _which(tool):
            try:
                handler([tool, "sh", "-c", link], check=False, timeout=20)
                return True, "Пояс применён ко всей системе"
            except Exception as error:  # noqa: BLE001
                return False, f"{tool}: {error}"
    return False, "нет прав root (doas/sudo): пояс сохранён только для LDE"


def _which(name: str) -> str | None:
    import shutil

    return shutil.which(name)


def validate_zone(zone: str) -> bool:
    try:
        zoneinfo.ZoneInfo(zone)
        return True
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False


def process_env(zone: str, base: dict | None = None) -> dict:
    """Окружение для запускаемых программ: TZ выбранного пояса."""
    env = dict(base if base is not None else os.environ)
    if validate_zone(zone):
        env["TZ"] = zone
    return env


__all__ = [
    "REGIONS", "COUNTRY_NAMES", "CITY_NAMES", "Zone", "ZoneIndex",
    "human_city", "human_country", "zone_time", "utc_offset_text",
    "abbreviation", "subsolar_point", "is_daylight", "terminator_lons",
    "system_timezone", "can_apply_system_timezone", "set_system_timezone",
    "validate_zone", "process_env",
]
