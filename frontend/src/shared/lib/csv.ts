export const csvCell = (value: string): string => {
  const first = Array.from(value).find(char => char.charCodeAt(0) > 32 && char.trim() !== "") ?? "";
  const text = /^[=+\-@]/.test(first) || [9, 10, 13].includes(value.charCodeAt(0))
    ? `'${value}`
    : value;
  return `"${text.replace(/"/g, '""')}"`;
};
