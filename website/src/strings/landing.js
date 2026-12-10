/* Landing page text, English and Arabic. Keep the two in step. */

const en = {
  nav: [
    { label: 'Docs', href: '#/docs' },
    { label: 'How it works', href: '#/docs/the-loop' },
    { label: 'Results', href: '#/docs/results' },
  ],
  navHome: 'NELLY home',
  navLabel: 'Primary navigation',
  menuLabel: 'Menu',
  signIn: 'Sign in',
  account: 'Account',
  downloadNav: 'Download NELLY',
  download: 'Download',
  toLight: 'Switch to light mode',
  toDark: 'Switch to dark mode',
  light: 'Light mode',
  dark: 'Dark mode',
  openMenu: 'Open menu',
  closeMenu: 'Close menu',
  langButton: 'ع',
  langLabel: 'اقرأ بالعربية',

  heroLabel: 'Overview',
  heroTitle: ['NELLY', 'Desktop agent'],
  heroLede: 'Give it a goal in plain words. NELLY reads your screen, does the clicking and typing across your apps, and asks you first before anything risky runs. For Windows, in English and Arabic.',
  heroCta: 'Download for Windows',
  heroLink: 'See it work',
  appAlt: 'The NELLY app: sessions on the left, a box to describe a task, and suggested tasks',

  featuresTitle: 'Features',
  features: [
    { n: '#1', tag: 'READ', title: 'Reads your screen', img: 'read',
      text: 'It looks at the windows, buttons and text on your PC to find what to click. Screens stay on your machine and are not saved.',
      plate: 'A scholar at his reading, 16th-century woodcut' },
    { n: '#2', tag: 'PLAN', title: 'Plans the steps', img: 'plan',
      text: "Before it acts, NELLY writes out the steps, so you see the route, not just the result. Like Toledo's astronomers charting the sky.",
      plate: 'Toletum, Frans Hogenberg, 16th century' },
    { n: '#3', tag: 'ASK', title: 'Asks before risky steps', img: 'ask',
      text: "It clicks and types across your apps, and stops to ask you before it sends, deletes or buys anything. Like the queen of al-Andalus who checked the stranger's face before she let him in.",
      plate: 'Iskandar and Qaydafa, queen of al-Andalus, Persian manuscript' },
    { n: '#4', tag: 'RECORD', title: 'Keeps a written report', img: 'record',
      text: 'Every run ends with a report: what it saw, what it did, and where it stopped and why. Easy to check, easy to trust.',
      plate: 'Averroes, engraving after Raphael, 1785' },
  ],

  ctaTitle: 'Bring NELLY to your desk',
  ctaSub: 'For Windows, in English and Arabic.',

  foot: 'NELLY · Graduation project, Egyptian Chinese University',
  footCredit: 'Images: works from al-Andalus, public domain. Averroes engraving: ',
  footDocs: 'Documentation',
};

const ar = {
  nav: [
    { label: 'الدليل', href: '#/docs' },
    { label: 'طريقة العمل', href: '#/docs/the-loop' },
    { label: 'النتائج', href: '#/docs/results' },
  ],
  navHome: 'الصفحة الرئيسية لـ NELLY',
  navLabel: 'التنقل الرئيسي',
  menuLabel: 'القائمة',
  signIn: 'تسجيل الدخول',
  account: 'حسابي',
  downloadNav: 'نزّل NELLY',
  download: 'التنزيل',
  toLight: 'التبديل إلى الوضع الفاتح',
  toDark: 'التبديل إلى الوضع الداكن',
  light: 'الوضع الفاتح',
  dark: 'الوضع الداكن',
  openMenu: 'فتح القائمة',
  closeMenu: 'إغلاق القائمة',
  langButton: 'EN',
  langLabel: 'Read in English',

  heroLabel: 'نظرة عامة',
  heroTitle: ['NELLY', 'وكيل سطح المكتب'],
  heroLede: 'اكتب هدفك بكلماتك. يقرأ NELLY شاشتك، ويتولّى النقر والكتابة في تطبيقاتك، ويستأذنك قبل أي خطوة فيها مخاطرة. لنظام Windows، بالعربية والإنجليزية.',
  heroCta: 'نزّل لنظام Windows',
  heroLink: 'شاهده وهو يعمل',
  appAlt: 'تطبيق NELLY: الجلسات على الجانب، ومربع لوصف المهمة، ومهام مقترحة',

  featuresTitle: 'المزايا',
  features: [
    { n: '#1', tag: 'قراءة', title: 'يقرأ شاشتك', img: 'read',
      text: 'ينظر إلى النوافذ والأزرار والنصوص على جهازك ليعرف أين ينقر. لقطات الشاشة تبقى على جهازك ولا تُحفظ.',
      plate: 'عالِم يقرأ، نقش خشبي من القرن السادس عشر' },
    { n: '#2', tag: 'تخطيط', title: 'يخطط للخطوات', img: 'plan',
      text: 'قبل أن يبدأ، يكتب NELLY الخطوات، فترى الطريق لا النتيجة فقط، كما رسم فلكيّو طليطلة خرائط السماء.',
      plate: 'طليطلة، فرانس هوخنبرخ، القرن السادس عشر' },
    { n: '#3', tag: 'استئذان', title: 'يستأذنك قبل الخطوات الحساسة', img: 'ask',
      text: 'ينقر ويكتب في تطبيقاتك، ويتوقف ليسألك قبل أن يرسل أو يحذف أو يشتري أي شيء، كملكة الأندلس التي تحقّقت من وجه الغريب قبل أن تسمح له بالدخول.',
      plate: 'الإسكندر وقيدافة ملكة الأندلس، مخطوطة فارسية' },
    { n: '#4', tag: 'تقرير', title: 'يكتب تقريرًا لكل مهمة', img: 'record',
      text: 'كل مهمة تنتهي بتقرير: ماذا رأى، وماذا فعل، وأين توقّف ولماذا. سهل المراجعة، وسهل الثقة.',
      plate: 'ابن رشد، نقش عن رافائيل، 1785' },
  ],

  ctaTitle: 'NELLY على مكتبك',
  ctaSub: 'لنظام Windows، بالعربية والإنجليزية.',

  foot: 'NELLY · مشروع تخرج، الجامعة المصرية الصينية',
  footCredit: 'الصور: أعمال من الأندلس، ملكية عامة. نقش ابن رشد: ',
  footDocs: 'الدليل',
};

export const LANDING = { en, ar };
