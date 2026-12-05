---
name: slugify
description: Convert text into a lowercase URL slug with words separated by single hyphens and punctuation removed. Use when the user asks for a slug, URL-safe identifier, filename-safe phrase or SEO path segment from a title or sentence.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Standard library only; no network, filesystem or shell access. Output is ASCII.
---

# Slugify

Turn arbitrary text into a deterministic, lowercase, hyphen-separated slug
suitable for URLs, filenames and identifiers.

## When to use

Use this skill when the user asks to:

- create a URL slug or pretty path from a title
- make a filename-safe or identifier-safe version of a phrase
- normalise a heading for an anchor or index key

Do not use it when the user wants the original punctuation preserved, wants a
human-readable title, or needs transliteration of non-Latin scripts. It is not a
general-purpose sanitiser for untrusted file paths.

## Input

Pass the full text exactly as supplied. It may be empty. Leading and trailing
whitespace does not affect the result.

## Output

The tool returns a plain string containing only `a-z`, `0-9` and single
hyphens. The string never starts or ends with a hyphen and never contains two
hyphens in a row. Input with no usable letters or digits returns an empty
string.

## Procedure

1. Collect the exact text to convert.
2. Call the `slugify` tool once with the full text.
3. Use the returned string as-is. Do not add, strip or re-case characters.
4. If the result is empty, tell the user the input had no letters or digits
   that can appear in an ASCII slug.
5. When the user needs a unique slug, append a counter or identifier yourself;
   the tool does not deduplicate.

## Rules

The transformation is applied in this order:

1. Unicode text is normalised with NFKD and combining accent marks are removed,
   so `café` becomes `cafe` and `crème` becomes `creme`.
2. The text is lowercased.
3. Every run of characters outside `a-z0-9` becomes one hyphen.
4. Leading and trailing hyphens are stripped.

As a result, apostrophes become word separators (`don't` becomes `don-t`) and
underscores become hyphens. Runs of spaces, punctuation or symbols collapse to a
single hyphen.

## Example

Input:

```text
  Hello, World!  Café & Crème -- 2026  edition
```

Output:

```text
hello-world-cafe-creme-2026-edition
```

Empty input returns an empty string.

## Limits

- Output is ASCII. Letters from scripts without a Latin decomposition, such as
  Cyrillic or Chinese, are treated as separators and disappear.
- Compatibility characters may decompose to several letters, for example `ﬁ`
  becomes `fi`.
- The tool never checks whether a slug is already taken.
- Text is treated as data; markup and URLs are slugified literally.

## Quality checklist

- [ ] The exact input text was passed to the tool.
- [ ] The returned string was used unchanged.
- [ ] An empty result was explained to the user.
- [ ] No uniqueness claim was made without an added identifier.
