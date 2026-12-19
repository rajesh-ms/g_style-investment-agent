---
name: G-Style Research
description: A local research desk for inspecting a synthetic operating margin comparison.
colors:
  teal: "#00685f"
  ink: "#142e37"
  subtle: "#4b626a"
  line: "#ccd9dc"
  wash: "#eef5f5"
  paper: "#fff"
typography:
  headline:
    fontFamily: '"Segoe UI", system-ui, sans-serif'
    fontSize: "2rem"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-.035em"
  title:
    fontSize: "1.35rem"
    lineHeight: 1.35
    letterSpacing: "-.02em"
  body:
    fontFamily: '"Segoe UI", system-ui, sans-serif'
    fontSize: "1rem"
    lineHeight: 1.5
  label:
    fontSize: ".875rem"
    fontWeight: 600
    lineHeight: 1.5
  question:
    fontSize: "1.25rem"
    fontWeight: 400
    letterSpacing: "-.012em"
  figure:
    fontSize: "2.125rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-.03em"
  delta:
    fontSize: "1.375rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-.018em"
rounded:
  control: "8px"
  panel: "14px"
  verdict: "24px"
spacing:
  field: "8px"
  row: "12px"
  compact: "18px"
  section: "20px"
  comparison: "24px"
components:
  composer:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.panel}"
    padding: "28px 32px"
  question:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.question}"
    rounded: "{rounded.control}"
    padding: "14px"
  button-primary:
    backgroundColor: "{colors.teal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.control}"
    padding: "11px 24px"
  button-primary-hover:
    backgroundColor: "#00544d"
  button-primary-active:
    backgroundColor: "#103942"
  button-link:
    backgroundColor: "transparent"
    textColor: "{colors.teal}"
    rounded: "{rounded.control}"
    padding: "6px 0"
  verdict:
    backgroundColor: "#fff1d8"
    textColor: "#764409"
    typography: "{typography.label}"
    rounded: "{rounded.verdict}"
    padding: "4px 12px"
  verdict-verified:
    backgroundColor: "#d6f4ea"
    textColor: "#05584d"
  comparison:
    padding: "22px 0"
  proof:
    backgroundColor: "{colors.wash}"
    rounded: "{rounded.control}"
    padding: "22px"
  alert:
    backgroundColor: "#ffeded"
    textColor: "#85352b"
    rounded: "{rounded.control}"
    padding: "14px 18px"
---

# Design System: G-Style Research

## Overview

**Creative North Star: "Research notebook"**

One question leads to one answer. The two annual figures read like entries in a statement, with the change beside them.

The calculation opens beneath the answer so the reader can check each figure without losing the comparison.

**Key Characteristics:**

- Paired figures with tabular numerals
- Explicit UTC times and written verdicts
- Source locators beside their inputs

## Colors

Deep teal marks actions and the change against cool white surfaces.

### Primary

- **Teal** (#00685f): primary fill, text buttons, caret, change and feedback confirmation.

### Neutral

- **Ink** (#142e37) and **Subtle** (#4b626a): figures and headings versus labels, summaries and times.
- **Paper** (#fff), **Wash** (#eef5f5) and **Line** (#ccd9dc): panels, inset evidence and rules on a #f4f7f8 canvas.
- **Masthead** (#103942): #f7ffff text, #8fe4cc mark and #b5f0e1 synthetic label.

## Typography

Segoe UI falls back to system-ui, then sans-serif. Tabular numerals align financial values. Source locators use native monospace at .875rem and wrap anywhere.

### Hierarchy

- The desk headline identifies the page. The answer title sits below it in scale; the guide uses 1.0625rem.
- Annual figures are the largest type. The smaller change spells out percentage points.
- Body copy stops at 66ch. Field labels use the same size as timestamps with more weight.

## Layout

The masthead and main column share an 810px maximum width and 24px side gutters. The masthead is at least 72px tall. Wrapping rows use 12px gaps. The answer starts 20px below the form.

At 700px and below, gutters shrink to 16px and panels use 18px padding. The headline and annual figures become 1.625rem, the change 1.1875rem and the question 1rem with 10px 8px padding. Time and submit controls stack at full width.

## Elevation & Depth

No shadows. White panels sit on the canvas. The evidence wash marks a section inside the answer.

## Shapes

Thin 1px rules divide periods. Panels have 14px corners, controls and insets 8px, and verdicts 24px. Arrow strokes use round caps and joins at 1.8 units.

## Components

- **Question form.** The question spans the panel above the UTC field and Ask. Standard fields have 10px 12px padding, a 46px minimum height and a #97adb3 border that turns teal on hover.
- **Buttons.** Filled buttons submit. Text buttons disclose details or restore the sample; hover and press turn them ink and underline them. Buttons are at least 44px tall and dim to 65% when disabled. Keyboard focus uses a 3px #247aa6 outline offset by 3px.
- **Answer.** The form and answer share a panel style. A mint Verified or amber Abstained or Blocked label sits beside the title. Only verified results show figures and the calculation control.
- **Comparison.** Two rules frame the years, arrow and right-aligned change. Below the mobile breakpoint the years stay paired with a 12px gap around the arrow; the change takes the next row.
- **Calculation.** The chevron turns 180° when expanded. Each source row pairs a 26% period column with inputs and locators. On phones the source columns stack.
- **Feedback.** The inline form uses a 14px grid gap. A teal receipt message confirms delivery. Red alerts distinguish failures from research verdicts.

## Do's and Don'ts

### Do:

- **Do** keep UTC visible beside the decision time.
- **Do** pair each source locator with its financial fact.

### Don't:

- **Don't** use color alone to convey a verdict.
- **Don't** present a measured change as an explanation of its cause.
