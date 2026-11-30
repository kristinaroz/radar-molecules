"""Где разработана молекула: компания, город, страна и координаты.

Порядок (первое сработавшее правило):
1. Ручные данные: developer_city / developer_company / developer_country.
2. Спонсор исследования — известная компания из справочника COMPANIES (город штаб-квартиры
   или главного R&D-центра). Статус «данные».
3. Спонсор совпадает с одним из мест проведения исследования (клиники, университеты,
   компании со своим центром) — город и координаты этого места из ClinicalTrials.gov.
   Статус «оценка».
4. Только страна по реестрам и местам исследований (как раньше), без города. «Оценка».
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from .events import normalize_country

# ключ → (название по-русски, страна, широта, долгота)
CITIES: dict[str, tuple[str, str, float, float]] = {
    # Китай
    "shanghai": ("Шанхай", "Китай", 31.23, 121.47), "beijing": ("Пекин", "Китай", 39.90, 116.41),
    "suzhou": ("Сучжоу", "Китай", 31.30, 120.58), "hangzhou": ("Ханчжоу", "Китай", 30.27, 120.16),
    "nanjing": ("Нанкин", "Китай", 32.06, 118.80),
    "lianyungang": ("Ляньюньган", "Китай", 34.60, 119.22),
    "jinan": ("Цзинань", "Китай", 36.65, 117.12),
    "shijiazhuang": ("Шицзячжуан", "Китай", 38.04, 114.51),
    "chengdu": ("Чэнду", "Китай", 30.57, 104.07), "guangzhou": ("Гуанчжоу", "Китай", 23.13, 113.26),
    "shenzhen": ("Шэньчжэнь", "Китай", 22.54, 114.06), "wuhan": ("Ухань", "Китай", 30.59, 114.31),
    "tianjin": ("Тяньцзинь", "Китай", 39.34, 117.36),
    "zhongshan": ("Чжуншань", "Китай", 22.52, 113.39), "yantai": ("Яньтай", "Китай", 37.46, 121.45),
    "taizhou": ("Тайчжоу", "Китай", 32.46, 119.92), "changsha": ("Чанша", "Китай", 28.23, 112.94),
    "xi'an": ("Сиань", "Китай", 34.34, 108.94), "xian": ("Сиань", "Китай", 34.34, 108.94),
    "chongqing": ("Чунцин", "Китай", 29.56, 106.55), "harbin": ("Харбин", "Китай", 45.80, 126.53),
    "shenyang": ("Шэньян", "Китай", 41.81, 123.43),
    "zhengzhou": ("Чжэнчжоу", "Китай", 34.75, 113.63), "hefei": ("Хэфэй", "Китай", 31.82, 117.23),
    "xiamen": ("Сямынь", "Китай", 24.48, 118.09), "qingdao": ("Циндао", "Китай", 36.07, 120.38),
    "wuxi": ("Уси", "Китай", 31.49, 120.31), "changzhou": ("Чанчжоу", "Китай", 31.81, 119.97),
    "zhuhai": ("Чжухай", "Китай", 22.27, 113.58), "fuzhou": ("Фучжоу", "Китай", 26.07, 119.30),
    "kunming": ("Куньмин", "Китай", 25.04, 102.71), "nanning": ("Наньнин", "Китай", 22.82, 108.37),
    "nanchang": ("Наньчан", "Китай", 28.68, 115.86), "lanzhou": ("Ланьчжоу", "Китай", 36.06, 103.83),
    "changchun": ("Чанчунь", "Китай", 43.82, 125.32), "taiyuan": ("Тайюань", "Китай", 37.87, 112.55),
    "urumqi": ("Урумчи", "Китай", 43.83, 87.62), "jiaxing": ("Цзясин", "Китай", 30.75, 120.76),
    "hong kong": ("Гонконг", "Китай", 22.32, 114.17), "taipei": ("Тайбэй", "Тайвань", 25.03, 121.57),
    # Япония
    "tokyo": ("Токио", "Япония", 35.68, 139.69), "osaka": ("Осака", "Япония", 34.69, 135.50),
    "kyoto": ("Киото", "Япония", 35.01, 135.77), "nagoya": ("Нагоя", "Япония", 35.18, 136.91),
    "yokohama": ("Иокогама", "Япония", 35.44, 139.64), "kobe": ("Кобе", "Япония", 34.69, 135.20),
    "fukuoka": ("Фукуока", "Япония", 33.59, 130.40), "sapporo": ("Саппоро", "Япония", 43.06, 141.35),
    "sendai": ("Сэндай", "Япония", 38.27, 140.87), "chiba": ("Тиба", "Япония", 35.61, 140.12),
    "kashiwa": ("Касива", "Япония", 35.87, 139.98), "tsukuba": ("Цукуба", "Япония", 36.08, 140.11),
    "kawasaki": ("Кавасаки", "Япония", 35.53, 139.70),
    "matsumoto": ("Мацумото", "Япония", 36.24, 137.97),
    "fujisawa": ("Фудзисава", "Япония", 35.34, 139.49),
    # Корея
    "seoul": ("Сеул", "Южная Корея", 37.57, 126.98), "incheon": ("Инчхон", "Южная Корея", 37.46, 126.71),
    "seongnam": ("Соннам", "Южная Корея", 37.42, 127.13),
    "daejeon": ("Тэджон", "Южная Корея", 36.35, 127.38),
    # США
    "new york": ("Нью-Йорк", "США", 40.71, -74.01), "rahway": ("Рауэй", "США", 40.61, -74.28),
    "princeton": ("Принстон", "США", 40.36, -74.67),
    "indianapolis": ("Индианаполис", "США", 39.77, -86.16),
    "north chicago": ("Норт-Чикаго", "США", 42.33, -87.84),
    "thousand oaks": ("Таузенд-Оукс", "США", 34.17, -118.84),
    "foster city": ("Фостер-Сити", "США", 37.56, -122.27),
    "tarrytown": ("Тарритаун", "США", 41.08, -73.86),
    "south san francisco": ("Южный Сан-Франциско", "США", 37.65, -122.41),
    "san francisco": ("Сан-Франциско", "США", 37.77, -122.42),
    "san diego": ("Сан-Диего", "США", 32.72, -117.16), "boston": ("Бостон", "США", 42.36, -71.06),
    "cambridge, ma": ("Кембридж (США)", "США", 42.37, -71.11),
    "wilmington": ("Уилмингтон", "США", 39.74, -75.55), "alameda": ("Аламида", "США", 37.77, -122.24),
    "bothell": ("Ботелл", "США", 47.76, -122.21), "seattle": ("Сиэтл", "США", 47.61, -122.33),
    "houston": ("Хьюстон", "США", 29.76, -95.37), "philadelphia": ("Филадельфия", "США", 39.95, -75.17),
    "new brunswick": ("Нью-Брансуик", "США", 40.49, -74.45), "raritan": ("Раритан", "США", 40.57, -74.63),
    "bethesda": ("Бетесда", "США", 38.98, -77.10), "durham": ("Дарем", "США", 35.99, -78.90),
    "los angeles": ("Лос-Анджелес", "США", 34.05, -118.24),
    "santa monica": ("Санта-Моника", "США", 34.02, -118.49),
    "redwood city": ("Редвуд-Сити", "США", 37.49, -122.24),
    "san carlos": ("Сан-Карлос", "США", 37.51, -122.26), "hayward": ("Хейуорд", "США", 37.67, -122.08),
    "waltham": ("Уолтем", "США", 42.38, -71.24), "lexington": ("Лексингтон", "США", 42.45, -71.23),
    "summit": ("Саммит", "США", 40.72, -74.36), "chicago": ("Чикаго", "США", 41.88, -87.63),
    "gaithersburg": ("Гейтерсберг", "США", 39.14, -77.20), "rockville": ("Роквилл", "США", 39.08, -77.15),
    "rochester": ("Рочестер", "США", 44.02, -92.47), "new haven": ("Нью-Хейвен", "США", 41.31, -72.92),
    "baltimore": ("Балтимор", "США", 39.29, -76.61), "pittsburgh": ("Питтсбург", "США", 40.44, -79.99),
    "palo alto": ("Пало-Альто", "США", 37.44, -122.14), "irvine": ("Ирвайн", "США", 33.68, -117.83),
    "nashville": ("Нашвилл", "США", 36.16, -86.78), "atlanta": ("Атланта", "США", 33.75, -84.39),
    # Европа и другие
    "basel": ("Базель", "Швейцария", 47.56, 7.59), "zurich": ("Цюрих", "Швейцария", 47.38, 8.54),
    "geneva": ("Женева", "Швейцария", 46.20, 6.14), "london": ("Лондон", "Великобритания", 51.51, -0.13),
    "cambridge": ("Кембридж", "Великобритания", 52.21, 0.12),
    "oxford": ("Оксфорд", "Великобритания", 51.75, -1.26), "paris": ("Париж", "Франция", 48.86, 2.35),
    "lyon": ("Лион", "Франция", 45.76, 4.84), "leverkusen": ("Леверкузен", "Германия", 51.03, 6.98),
    "berlin": ("Берлин", "Германия", 52.52, 13.40), "ingelheim": ("Ингельхайм", "Германия", 49.97, 8.06),
    "darmstadt": ("Дармштадт", "Германия", 49.87, 8.65), "mainz": ("Майнц", "Германия", 49.99, 8.25),
    "munich": ("Мюнхен", "Германия", 48.14, 11.58), "tubingen": ("Тюбинген", "Германия", 48.52, 9.06),
    "heidelberg": ("Гейдельберг", "Германия", 49.40, 8.67),
    "copenhagen": ("Копенгаген", "Дания", 55.68, 12.57), "bagsvaerd": ("Багсвер", "Дания", 55.76, 12.45),
    "brussels": ("Брюссель", "Бельгия", 50.85, 4.35), "mechelen": ("Мехелен", "Бельгия", 51.03, 4.48),
    "ghent": ("Гент", "Бельгия", 51.05, 3.72), "amsterdam": ("Амстердам", "Нидерланды", 52.37, 4.90),
    "leiden": ("Лейден", "Нидерланды", 52.16, 4.49), "stockholm": ("Стокгольм", "Швеция", 59.33, 18.07),
    "milan": ("Милан", "Италия", 45.46, 9.19), "rome": ("Рим", "Италия", 41.90, 12.50),
    "madrid": ("Мадрид", "Испания", 40.42, -3.70), "barcelona": ("Барселона", "Испания", 41.39, 2.17),
    "dublin": ("Дублин", "Ирландия", 53.35, -6.26), "vienna": ("Вена", "Австрия", 48.21, 16.37),
    "budapest": ("Будапешт", "Венгрия", 47.50, 19.04), "oslo": ("Осло", "Норвегия", 59.91, 10.75),
    "helsinki": ("Хельсинки", "Финляндия", 60.17, 24.94),
    "tel aviv": ("Тель-Авив", "Израиль", 32.09, 34.78), "jerusalem": ("Иерусалим", "Израиль", 31.77, 35.21),
    "rehovot": ("Реховот", "Израиль", 31.89, 34.81), "mumbai": ("Мумбаи", "Индия", 19.08, 72.88),
    "hyderabad": ("Хайдарабад", "Индия", 17.39, 78.49), "ahmedabad": ("Ахмадабад", "Индия", 23.02, 72.57),
    "bangalore": ("Бангалор", "Индия", 12.97, 77.59), "new delhi": ("Нью-Дели", "Индия", 28.61, 77.21),
    "moscow": ("Москва", "Россия", 55.76, 37.62), "saint petersburg": ("Санкт-Петербург", "Россия", 59.94, 30.31),
    "toronto": ("Торонто", "Канада", 43.65, -79.38), "montreal": ("Монреаль", "Канада", 45.50, -73.57),
    "vancouver": ("Ванкувер", "Канада", 49.28, -123.12),
    "melbourne": ("Мельбурн", "Австралия", -37.81, 144.96), "sydney": ("Сидней", "Австралия", -33.87, 151.21),
    "singapore": ("Сингапур", "Сингапур", 1.35, 103.82),
    "sao paulo": ("Сан-Паулу", "Бразилия", -23.55, -46.63),
    "istanbul": ("Стамбул", "Турция", 41.01, 28.98), "almaty": ("Алматы", "Казахстан", 43.24, 76.89),
    "minsk": ("Минск", "Беларусь", 53.90, 27.56),
}
# русские названия городов тоже работают в ручных данных
_RU_INDEX = {v[0].lower(): k for k, v in CITIES.items()}
_RU_INDEX.update({"санкт петербург": "saint petersburg", "петербург": "saint petersburg",
                  "кембридж": "cambridge"})
CAPITALS = {"Китай": "beijing", "Япония": "tokyo", "США": "new york", "Южная Корея": "seoul",
            "Тайвань": "taipei", "Швейцария": "basel", "Великобритания": "london",
            "Франция": "paris", "Германия": "berlin", "Дания": "copenhagen", "Бельгия": "brussels",
            "Нидерланды": "amsterdam", "Швеция": "stockholm", "Италия": "milan", "Испания": "madrid",
            "Ирландия": "dublin", "Израиль": "tel aviv", "Индия": "mumbai", "Россия": "moscow",
            "Канада": "toronto", "Австралия": "melbourne", "Сингапур": "singapore",
            "Казахстан": "almaty", "Беларусь": "minsk"}

# регулярное выражение по имени спонсора → (компания, город)
COMPANIES: list[tuple[str, str, str]] = [
    # Китай
    (r"hengrui", "Jiangsu Hengrui", "lianyungang"), (r"beigene|beone", "BeiGene", "beijing"),
    (r"hutchmed|hutchison medi", "HUTCHMED", "shanghai"), (r"innovent", "Innovent", "suzhou"),
    (r"junshi", "Junshi Biosciences", "shanghai"), (r"akeso", "Akeso", "zhongshan"),
    (r"zai lab", "Zai Lab", "shanghai"), (r"\bcspc\b|shijiazhuang pharm", "CSPC", "shijiazhuang"),
    (r"chia tai tianqing|\bcttq\b", "Chia Tai Tianqing", "lianyungang"),
    (r"qilu", "Qilu Pharmaceutical", "jinan"), (r"hansoh", "Hansoh", "shanghai"),
    (r"simcere", "Simcere", "nanjing"), (r"kelun", "Kelun", "chengdu"),
    (r"remegen", "RemeGen", "yantai"), (r"haihe", "Haihe Biopharma", "shanghai"),
    (r"allist", "Allist", "shanghai"), (r"ascentage", "Ascentage", "suzhou"),
    (r"alphamab", "Alphamab", "suzhou"), (r"mabwell", "Mabwell", "shanghai"),
    (r"henlius", "Henlius", "shanghai"), (r"luye", "Luye Pharma", "yantai"),
    (r"haisco", "Haisco", "chengdu"), (r"fosun", "Fosun Pharma", "shanghai"),
    (r"betta pharm", "Betta", "hangzhou"), (r"dizal", "Dizal", "shanghai"),
    (r"chipscreen", "Chipscreen", "shenzhen"), (r"jacobio", "Jacobio", "beijing"),
    (r"innocare", "InnoCare", "beijing"), (r"harbour biomed", "Harbour BioMed", "shanghai"),
    (r"\bi-mab\b", "I-Mab", "shanghai"), (r"everest medicines", "Everest Medicines", "shanghai"),
    (r"cstone", "CStone", "suzhou"), (r"biotheus", "Biotheus", "zhuhai"),
    (r"sichuan baili|biokin", "Baili-Bio", "chengdu"), (r"genor", "Genor", "shanghai"),
    (r"hisun", "Hisun", "taizhou"), (r"shanghai pharma", "Shanghai Pharma", "shanghai"),
    (r"zelgen", "Zelgen", "suzhou"), (r"kintor", "Kintor", "suzhou"),
    (r"gloria pharm", "Gloria", "harbin"), (r"xuanzhu|sihuan", "Sihuan/Xuanzhu", "beijing"),
    (r"sino biopharm", "Sino Biopharm", "lianyungang"), (r"tasly", "Tasly", "tianjin"),
    (r"wuxi (apptec|biologics)", "WuXi", "shanghai"), (r"biocytogen", "Biocytogen", "beijing"),
    (r"legend biotech", "Legend Biotech", "nanjing"), (r"jw therapeutics", "JW Therapeutics", "shanghai"),
    (r"carsgen", "CARsgen", "shanghai"), (r"gracell", "Gracell", "suzhou"),
    # Корея
    (r"yuhan", "Yuhan", "seoul"), (r"celltrion", "Celltrion", "incheon"),
    (r"samsung bio", "Samsung Bioepis", "incheon"), (r"hanmi", "Hanmi", "seoul"),
    (r"daewoong", "Daewoong", "seoul"), (r"chong kun dang", "Chong Kun Dang", "seoul"),
    (r"abl ?bio", "ABL Bio", "seongnam"),
    # Япония
    (r"takeda", "Takeda", "tokyo"), (r"daiichi", "Daiichi Sankyo", "tokyo"),
    (r"astellas", "Astellas", "tokyo"), (r"eisai", "Eisai", "tokyo"), (r"chugai", "Chugai", "tokyo"),
    (r"otsuka", "Otsuka", "tokyo"), (r"ono pharm", "Ono Pharmaceutical", "osaka"),
    (r"shionogi", "Shionogi", "osaka"), (r"sumitomo|dainippon", "Sumitomo Pharma", "osaka"),
    (r"kyowa kirin|kyowa hakko", "Kyowa Kirin", "tokyo"),
    (r"mitsubishi tanabe|tanabe", "Mitsubishi Tanabe", "osaka"), (r"taiho", "Taiho", "tokyo"),
    (r"santen", "Santen", "osaka"), (r"kissei", "Kissei", "matsumoto"),
    (r"meiji seika", "Meiji Seika", "tokyo"), (r"nippon shinyaku", "Nippon Shinyaku", "kyoto"),
    (r"\bkowa\b", "Kowa", "nagoya"), (r"zeria", "Zeria", "tokyo"), (r"kaken", "Kaken", "tokyo"),
    (r"japan tobacco|torii", "Japan Tobacco", "tokyo"), (r"asahi kasei", "Asahi Kasei Pharma", "tokyo"),
    (r"maruho", "Maruho", "osaka"), (r"mochida", "Mochida", "tokyo"),
    (r"nippon kayaku", "Nippon Kayaku", "tokyo"), (r"toray", "Toray", "tokyo"),
    (r"fujifilm", "FUJIFILM", "tokyo"), (r"peptidream", "PeptiDream", "kawasaki"),
    (r"symbio", "SymBio", "tokyo"), (r"nxera|sosei", "Nxera", "tokyo"), (r"kyorin", "Kyorin", "tokyo"),
    (r"teijin", "Teijin Pharma", "tokyo"), (r"sawai", "Sawai", "osaka"), (r"jcr pharm", "JCR", "kobe"),
    (r"national cancer center,? japan|national cancer center hospital east", "NCC Japan", "tokyo"),
    (r"japan clinical oncology group|\bjcog\b", "JCOG", "tokyo"),
    (r"west japan oncology|\bwjog\b", "WJOG", "osaka"),
    # США
    (r"pfizer", "Pfizer", "new york"), (r"merck sharp|\bmsd\b|merck & co", "MSD", "rahway"),
    (r"bristol|\bbms\b", "Bristol Myers Squibb", "princeton"), (r"lilly", "Eli Lilly", "indianapolis"),
    (r"abbvie", "AbbVie", "north chicago"), (r"amgen", "Amgen", "thousand oaks"),
    (r"gilead", "Gilead", "foster city"), (r"regeneron", "Regeneron", "tarrytown"),
    (r"genentech", "Genentech", "south san francisco"),
    (r"janssen|johnson & johnson", "Johnson & Johnson", "raritan"),
    (r"vertex", "Vertex", "boston"), (r"moderna", "Moderna", "cambridge, ma"),
    (r"biogen", "Biogen", "cambridge, ma"), (r"incyte", "Incyte", "wilmington"),
    (r"exelixis", "Exelixis", "alameda"), (r"seagen|seattle genetics", "Seagen", "bothell"),
    (r"alnylam", "Alnylam", "cambridge, ma"), (r"kite", "Kite", "santa monica"),
    (r"iovance", "Iovance", "san carlos"), (r"mirati", "Mirati", "san diego"),
    (r"arcus bio", "Arcus", "hayward"), (r"revolution medicines", "Revolution Medicines", "redwood city"),
    (r"nuvalent", "Nuvalent", "cambridge, ma"), (r"blueprint", "Blueprint", "cambridge, ma"),
    (r"agios", "Agios", "cambridge, ma"), (r"neurocrine", "Neurocrine", "san diego"),
    (r"national cancer institute|\bnci\b", "NCI", "bethesda"),
    (r"m\.? ?d\.? anderson", "MD Anderson", "houston"),
    (r"memorial sloan", "Memorial Sloan Kettering", "new york"),
    (r"dana[- ]farber", "Dana-Farber", "boston"), (r"mayo clinic", "Mayo Clinic", "rochester"),
    # Европа и другие
    (r"novartis", "Novartis", "basel"), (r"roche|hoffmann", "Roche", "basel"),
    (r"astrazeneca", "AstraZeneca", "cambridge"), (r"glaxo|\bgsk\b", "GSK", "london"),
    (r"sanofi", "Sanofi", "paris"), (r"bayer", "Bayer", "leverkusen"),
    (r"boehringer", "Boehringer Ingelheim", "ingelheim"), (r"novo nordisk", "Novo Nordisk", "bagsvaerd"),
    (r"merck kgaa|emd serono", "Merck KGaA", "darmstadt"), (r"\bucb\b", "UCB", "brussels"),
    (r"ipsen", "Ipsen", "paris"), (r"servier", "Servier", "paris"), (r"galapagos", "Galapagos", "mechelen"),
    (r"argenx", "argenx", "ghent"), (r"biontech", "BioNTech", "mainz"), (r"curevac", "CureVac", "tubingen"),
    (r"jazz pharm", "Jazz", "dublin"), (r"teva", "Teva", "tel aviv"), (r"sun pharma", "Sun Pharma", "mumbai"),
    (r"dr\.? reddy", "Dr. Reddy's", "hyderabad"), (r"zydus|cadila", "Zydus", "ahmedabad"),
    (r"glenmark", "Glenmark", "mumbai"), (r"biocon", "Biocon", "bangalore"),
    (r"biocad", "BIOCAD", "saint petersburg"), (r"r-pharm", "Р-Фарм", "moscow"),
    (r"gedeon richter", "Gedeon Richter", "budapest"),
]
ACADEMIC = {"NCI", "MD Anderson", "Memorial Sloan Kettering", "Dana-Farber", "Mayo Clinic",
            "NCC Japan", "JCOG", "WJOG"}
_COMPANY_RE = [(re.compile(rx, re.IGNORECASE), name, city) for rx, name, city in COMPANIES]

GENERIC = {"co", "ltd", "inc", "llc", "corp", "corporation", "company", "limited", "the", "of",
           "and", "group", "holdings", "plc", "ag", "sa", "gmbh", "kk", "pharmaceutical",
           "pharmaceuticals", "pharma", "biopharma", "biotech", "biotechnology", "biosciences",
           "therapeutics", "medicine", "medicines", "science", "sciences", "affiliated",
           "first", "second", "third", "center", "centre", "hospital", "people's", "peoples"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9']+", (text or "").lower()) if t}


def city(name: str) -> tuple[str, tuple] | None:
    """Ключ и данные города по английскому или русскому названию."""
    n = (name or "").strip().lower()
    key = n if n in CITIES else _RU_INDEX.get(n)
    return (key, CITIES[key]) if key else None


@lru_cache(maxsize=4096)
def company_of(sponsor: str) -> tuple[str, str] | None:
    for rx, name, c in _COMPANY_RE:
        if rx.search(sponsor or ""):
            return name, c
    return None


def sponsor_sites(sponsor: str, locations: list[dict], limit: int = 3) -> list[dict]:
    """Места исследования, совпадающие со спонсором («Fudan University» →
    «Fudan University Shanghai Cancer Center»): город и координаты разработчика."""
    key = _tokens(sponsor) - GENERIC
    if not any(len(t) >= 4 for t in key):
        return []
    out, seen = [], set()
    for loc in locations or []:
        ft = _tokens(loc.get("facility", ""))
        if not (key <= ft or (len(key) >= 3 and len(key & ft) >= len(key) - 1)):
            continue
        c = (loc.get("city") or "").strip()
        if not c or c.lower() in seen:
            continue
        seen.add(c.lower())
        gp = loc.get("geoPoint") or {}
        out.append({"facility": loc.get("facility", ""), "city": c,
                    "country": normalize_country(loc.get("country", "")),
                    "lat": gp.get("lat"), "lon": gp.get("lon")})
        if len(out) >= limit:
            break
    return out


def _from_city_key(key: str, company: str, kind: str, basis: str) -> dict:
    ru, country, lat, lon = CITIES[key]
    return {"company": company, "city": ru, "country": country, "lat": lat, "lon": lon,
            "kind": kind, "basis": basis}


def resolve_developer(mol: dict, manual: dict) -> dict:
    def mv(f):
        return str((manual.get(f) or {}).get("value", "") or "").strip()
    def mk(f):
        k = (manual.get(f) or {}).get("kind", "наблюдение")
        return "оценка" if k == "оценка" else "данные"

    # 1. ручные данные
    m_city, m_company, m_country = mv("developer_city"), mv("developer_company"), mv("developer_country")
    if m_city and city(m_city):
        return _from_city_key(city(m_city)[0], m_company, mk("developer_city"), "ручные данные")
    if m_country:
        country = normalize_country(m_country.capitalize())
        cap = CAPITALS.get(country)
        if cap:
            d = _from_city_key(cap, m_company, mk("developer_country"),
                               "ручные данные (город не указан — показана столица)")
            return {**d, "city_exact": False}
        return {"company": m_company, "city": m_city, "country": country, "lat": None,
                "lon": None, "kind": mk("developer_country"), "basis": "ручные данные"}

    # 2. спонсор — известная компания (сначала компании-спонсоры, самый частый первым)
    counts = mol.get("sponsor_counts") or {s: 1 for s in mol.get("sponsors", [])}
    industry = set(mol.get("industry_sponsors", []))
    order = sorted(counts, key=lambda s: (s not in industry, -counts[s], s))
    academic_hit = None
    for sp in order:
        hit = company_of(sp)
        if hit and hit[0] in ACADEMIC:          # NCI, MD Anderson… ведут исследования,
            academic_hit = academic_hit or (sp, hit)   # но не разрабатывают молекулы
            continue
        if hit:
            return _from_city_key(hit[1], hit[0], "данные", f"спонсор: {sp}")

    # 3. спонсор совпал с местом исследования
    sites = mol.get("sponsor_sites") or []
    if sites:
        top = Counter(s["city"] for s in sites).most_common(1)[0][0]
        s = next(x for x in sites if x["city"] == top)
        c = city(s["city"])
        lat, lon = s.get("lat"), s.get("lon")
        if (lat is None or lon is None) and c:
            lat, lon = c[1][2], c[1][3]
        if lat is not None and lon is not None:
            name = c[1][0] if c else s["city"]
            return {"company": s.get("sponsor", ""), "city": name, "country": s["country"],
                    "lat": lat, "lon": lon, "kind": "оценка",
                    "basis": f"спонсор ведёт исследование у себя: {s['facility']}"}

    # 2б. исследование ведёт научный центр — город условный
    if academic_hit:
        sp, (name, ckey) = academic_hit
        return _from_city_key(ckey, name, "оценка",
                              f"исследование ведёт {sp} — это научный центр, а не разработчик")

    # 4. только страна — по реестрам и местам исследований
    regs, countries = set(mol.get("registries", [])), mol.get("countries", [])
    if regs & {"ChiCTR", "CDE"} or countries == ["Китай"]:
        country = "Китай"
    elif regs & {"jRCT", "JPRN"} or countries == ["Япония"]:
        country = "Япония"
    elif "США" in countries:
        country = "США"
    else:
        return {"company": "", "city": "", "country": "", "lat": None, "lon": None,
                "kind": "нет данных", "basis": "разработчик не определён"}
    return {"company": "", "city": "", "country": country, "lat": None, "lon": None,
            "kind": "оценка", "basis": "страна по реестрам и местам исследований"}
