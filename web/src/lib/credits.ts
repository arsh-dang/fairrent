// The landing page's credits: the same words the report carries (rules.py). A test holds them equal.
export const CREDITS = [
  "© State of New South Wales. For current information go to www.nsw.gov.au.",
  "Source: Australian Bureau of Statistics",
  "Licence: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Figures are calculated from this data.",
] as const;
// one name for what is covered: the footer and the not-covered message both use it
export const COVERED = "New South Wales";
export const GENERAL_INFORMATION = "General information, not advice.";
export const REPO_URL = "https://github.com/arsh-dang/fairrent";
export const AUTHOR = "Arsh Dang";
export const AUTHOR_GITHUB = "https://github.com/arsh-dang";
// set only from the author: never guessed
export const LINKEDIN_URL: string | null = null;
