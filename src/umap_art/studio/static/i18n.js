import en from './locales/en.js';
import tr from './locales/tr.js';
import pt from './locales/pt.js';
import pl from './locales/pl.js';
import uk from './locales/uk.js';
import ru from './locales/ru.js';
import es from './locales/es.js';
import de from './locales/de.js';
import fr from './locales/fr.js';
import it from './locales/it.js';
import ja from './locales/ja.js';
import ko from './locales/ko.js';
import zhCN from './locales/zh-CN.js';

const catalogs = { en, tr, pt, pl, uk, ru, es, de, fr, it, ja, ko, 'zh-CN': zhCN };
export const languageOptions = [
  ['en', 'English'],
  ['tr', 'Türkçe'],
  ['pt', 'Português'],
  ['pl', 'Polski'],
  ['uk', 'Українська'],
  ['ru', 'Русский'],
  ['es', 'Español'],
  ['de', 'Deutsch'],
  ['fr', 'Français'],
  ['it', 'Italiano'],
  ['ja', '日本語'],
  ['ko', '한국어'],
  ['zh-CN', '简体中文'],
];

const storageKey = 'umap-studio-language';
const supported = value => Object.hasOwn(catalogs, value) ? value : 'en';

export let language = supported(localStorage.getItem(storageKey));
document.documentElement.lang = language;

export const t = (key, locale = language) => catalogs[locale]?.[key] ?? catalogs.en[key] ?? key;

export function setLanguage(value) {
  language = supported(value);
  localStorage.setItem(storageKey, language);
  document.documentElement.lang = language;
}
