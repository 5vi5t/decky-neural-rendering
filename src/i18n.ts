export const ru = typeof navigator !== "undefined" && navigator.language?.startsWith("ru");
export const tr = (en: string, russian: string) => (ru ? russian : en);

const backendMap: Array<[RegExp, string]> = [
  [/^Close the game, then try again\.$/i, "Закройте игру и повторите."],
  [/^Pending transaction\. Recover files first\.$/i, "Есть незавершённая транзакция. Сначала восстановите файлы."],
  [/^Revision changed\. Refresh game and review before retrying\.$/i, "Состояние игры изменилось. Обновите данные и проверьте снова."],
  [/^File plan changed\. Review conflicts again\.$/i, "План файлов изменился. Проверьте конфликты повторно."],
  [/^Connect this game first$/i, "Сначала подключите эту игру."],
  [/^Game not found\. Refresh the library\.$/i, "Игра не найдена. Обновите библиотеку."],
  [/^This directory is managed for another game$/i, "Эта папка уже управляется для другой игры."],
  [/^Installation cancelled\.$/i, "Установка отменена."],
  [/^Steam launch options set\.$/i, "Параметры запуска Steam установлены."],
  [/^Steam launch options already set\.$/i, "Параметры запуска Steam уже настроены."],
  [/^Steam launch options updated\.$/i, "Параметры запуска Steam обновлены."],
  [/^Steam launch options restored\.$/i, "Параметры запуска Steam восстановлены."],
  [/^Steam launch options left unchanged\.$/i, "Параметры запуска Steam не изменены."],
  [/^Check your Steam launch options\.$/i, "Проверьте параметры запуска Steam вручную."],
  [/^Timed out\. Check your connection and retry\.$/i, "Время ожидания истекло. Проверьте соединение и повторите."],
];

export function localizeText(text: string): string {
  if (!ru || !text) return text;
  for (const [pattern, localized] of backendMap) {
    if (pattern.test(text)) return localized;
  }
  return text;
}
