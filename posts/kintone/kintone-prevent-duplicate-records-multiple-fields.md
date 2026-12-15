---
title: How to Prevent Duplicate Kintone Records Based on Two Fields
date: 2026-12-15
category: kintone
tags: [Forms, Validation, REST API, Queries]
slug: kintone-prevent-duplicate-records-multiple-fields
description: Check the app for a record with the same combination of values, such as the same employee and the same date, and stop the save with JavaScript.
---

You want only one record for each combination of values, for example one timesheet for each employee on each day. Kintone's **Prohibit duplicate values** setting only checks one field at a time. It would stop the same employee from ever having a second timesheet, which is not what you want. To check two fields together, you have to search the app for a matching record with JavaScript when the record is saved.

## Stop the save when a matching record exists

```js
(() => {
  'use strict';

  const KEY_FIELDS = ['Employee_ID', 'Work_date'];

  const EVENTS = [
    'app.record.create.submit',
    'app.record.edit.submit',
    'app.record.index.edit.submit',
  ];

  const quote = (value) => `"${value.replace(/["\\]/g, '\\$&')}"`;

  kintone.events.on(EVENTS, async (event) => {
    const record = event.record;

    const values = KEY_FIELDS.map((code) => record[code].value);
    if (values.some((value) => !value)) {
      return event;
    }

    const conditions = KEY_FIELDS.map((code, i) => `${code} = ${quote(values[i])}`);
    if (event.recordId) {
      conditions.push(`$id != ${event.recordId}`);
    }

    try {
      const resp = await kintone.api(kintone.api.url('/k/v1/records.json', true), 'GET', {
        app: kintone.app.getId(),
        query: `${conditions.join(' and ')} limit 1`,
        fields: ['$id'],
      });

      if (resp.records.length > 0) {
        const id = resp.records[0].$id.value;
        event.error = `A record for this employee and date already exists (record ${id}).`;
      }
    } catch (error) {
      event.error = 'Could not check for duplicate records. Please try again.';
    }
    return event;
  });
})();
```

To set it up:

1. On the form, add a Text field with the field code `Employee_ID` and a Date field with the field code `Work_date`.
2. [Upload the file](/kintone/kintone-upload-javascript-css/).
3. Save a record, then try to save a second record with the same employee and date. The save should stop with a message at the top of the record.

## How it works

The `submit` events run when someone clicks **Save**, before the record is saved. The handler is an `async` function, so Kintone waits for the search to finish before it decides whether to save. Setting `event.error` and returning the event cancels the save and shows the message, just like in [How to Add Custom Validation to a Kintone Record Using JavaScript](/kintone/kintone-custom-validation-javascript/).

`app.record.index.edit.submit` is the same event for a record edited in place on the record list. Without it, someone could change the date on the list and make a duplicate.

The query looks like this for a record that is being edited:

```text
Employee_ID = "E-102" and Work_date = "2026-12-15" and $id != 37 limit 1
```

- `quote()` puts double quotes around each value and adds a `\` before any `"` or `\` inside it, so a value with quotes can't break the query.
- `$id` is the record ID. When someone edits a record, the search would always find the record itself, so `$id != ...` leaves it out. A new record has no `event.recordId` yet, so this condition is only added when editing.
- `limit 1` is enough, because you only need to know if one match exists. `fields: ['$id']` asks for the record ID only, which keeps the response small.

If one of the key fields is empty, the handler skips the check. To make sure both fields are always filled in, turn on **Required field** in their settings.

If the search fails, for example because of a network error, the code blocks the save and asks the person to try again. If you would rather let the record save when the check can't run, remove the line inside `catch`.

## Use more fields or other field types

Add more field codes to `KEY_FIELDS` to check three or more fields together. Each one adds another `and` condition.

The `=` operator works for Text, Number, Date, and Date and time fields. Drop-down and Radio button fields need `in` instead:

```js
const conditions = [
  `Employee_ID = ${quote(record.Employee_ID.value)}`,
  `Work_date = ${quote(record.Work_date.value)}`,
  `Shift in (${quote(record.Shift.value)})`,
];
```

To build more complex queries, see [How to Query Another Kintone App With Multiple Conditions](/kintone/kintone-query-another-app-multiple-conditions/).

## Show the error on a field instead

To show the message under a field rather than at the top of the record, set `error` on that field:

```js
record.Work_date.error = 'This employee already has a record for this date.';
```

The save is cancelled in the same way.

## Things to keep in mind

The check only runs when someone saves a record from the form or the record list on desktop. It does not run for:

- the mobile view, which needs the same code with `mobile.app.record.create.submit` and `mobile.app.record.edit.submit`
- records added from a CSV file or through the REST API
- two people who save the same values at almost the same time, because both checks can run before either record exists

For a hard rule that nothing can get around, combine the values into one field and turn on **Prohibit duplicate values** for it. For example, a Text field `Timesheet_key` with the value `E-102_2026-12-15`, set by JavaScript or by the person importing the file. Kintone then checks that field on every save, including imports. The JavaScript check above is still useful, because it gives a clear message that names the existing record.

**References**

1. [Record Create Submit event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/create/create-submit-event/)
2. [Record Edit Submit event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/edit/edit-submit-event/)
3. [Event Object Actions – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/event-object-actions/)
4. [Query String – Kintone Developer Program](https://kintone.dev/en/docs/kintone/overview/query-string/)
5. [Get Records – Kintone Developer Program](https://kintone.dev/en/docs/kintone/rest-api/records/get-records/)
