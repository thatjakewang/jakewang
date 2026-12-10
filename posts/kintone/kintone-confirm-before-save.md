---
title: How to Ask for Confirmation Before Saving a Kintone Record
date: 2026-12-10
category: kintone
tags: [Forms, Validation, Process Management]
slug: kintone-confirm-before-save
description: Use confirm() in Kintone submit, status and delete events to ask "Are you sure?" before a record with an unusual value is saved, rejected or deleted.
---

Some values are allowed but unusual, for example a `Discount` of 50% or a `Total` over 1,000,000. You don't want to block them with an error, because sometimes they are right. You only want the person to stop and look again before the record is saved. Kintone has no setting for this, but a few lines of JavaScript can show an **OK** / **Cancel** box and stop the save when the person clicks **Cancel**.

## Ask before saving a large value

```js
(() => {
  'use strict';

  const FIELD = 'Total';
  const LIMIT = 1000000;

  const EVENTS = [
    'app.record.create.submit',
    'app.record.edit.submit',
    'app.record.index.edit.submit',
  ];

  kintone.events.on(EVENTS, (event) => {
    const total = Number(event.record[FIELD].value);

    if (total > LIMIT) {
      const ok = confirm(
        `The total is ${total.toLocaleString()}. That is more than usual.\n\nSave anyway?`
      );
      if (!ok) {
        return false;
      }
    }
    return event;
  });
})();
```

To set it up:

1. Change `FIELD` to the field code of your Number or Calculated field, and `LIMIT` to the value that should start the question.
2. [Upload the file](/kintone/kintone-upload-javascript-css/).
3. Enter a value over the limit, click **Save**, and try both **OK** and **Cancel**.

The `submit` events run when someone clicks **Save**, before the record is saved. `confirm()` shows the browser's own box with **OK** and **Cancel**, and it waits until the person clicks one. It returns `true` for **OK** and `false` for **Cancel**.

Returning `false` from the handler cancels the save. Kintone shows no message, and the form stays open with everything the person typed, so they can fix the value and click **Save** again. Returning the event saves the record as normal.

`app.record.index.edit.submit` is the same event for a record edited in place on the record list. Without it, a large total could be saved from the list with no question.

A Number field's value is a string, such as `"1500000"`, so `Number()` turns it into a number before the compare. An empty field gives `0`, which is under the limit, so no question is asked.

## Ask only when a value changed

On the edit screen, the question comes up every time the record is saved, even when someone only fixed a typo in another field. To ask only when the total itself changed, keep the old value when the edit screen opens:

```js
let oldTotal = null;

kintone.events.on('app.record.edit.show', (event) => {
  oldTotal = event.record.Total.value;
  return event;
});

kintone.events.on('app.record.edit.submit', (event) => {
  const value = event.record.Total.value;
  if (value !== oldTotal && Number(value) > 1000000) {
    if (!confirm('The total is more than usual. Save anyway?')) {
      return false;
    }
  }
  return event;
});
```

`app.record.edit.show` runs once when the edit screen opens, so `oldTotal` holds the value from before any change.

## Ask before a status action

Some workflow actions are hard to undo, such as **Reject** or **Cancel order**. The status buttons run `app.record.detail.process.proceed`, not the `submit` events, so the question needs its own handler:

```js
kintone.events.on('app.record.detail.process.proceed', (event) => {
  if (event.action.value !== 'Reject') {
    return event;
  }

  if (!confirm('Reject this request? The requester will have to start again.')) {
    return false;
  }
  return event;
});
```

`event.action.value` is the name of the button that was clicked. Change `'Reject'` to the name of your action, exactly as it is in the process management settings. Returning `false` leaves the record in its current status.

## Stop a delete instead of asking

Kintone already asks "Delete this record?" before it deletes one, so a second question doesn't help much. A rule is more useful, for example not letting anyone delete a record that is already `Approved`:

```js
const DELETE_EVENTS = [
  'app.record.detail.delete.submit',
  'app.record.index.delete.submit',
];

kintone.events.on(DELETE_EVENTS, (event) => {
  if (event.record.Approved.value === 'Yes') {
    event.error = 'Approved records can\'t be deleted. Ask an admin to change the record first.';
  }
  return event;
});
```

These events run after the person clicks **Delete** in Kintone's own box. Setting `event.error` cancels the delete and shows the message at the top of the screen. The first event is for the record details screen, and the second is for the delete icon on the record list.

## Things to keep in mind

`confirm()` is a plain browser box. You can't change its buttons or style, and its title shows the site address. It is still the simplest choice, because it stops the script until the person answers.

This file only runs on the desktop. The mobile view needs the same code with the event names that start with `mobile.`, such as `mobile.app.record.create.submit`. There is no mobile event for deleting from the record list.

A question can always be answered with **OK**. If a value must never be saved, show an error instead, as in [How to Add Custom Validation to a Kintone Record Using JavaScript](/kintone/kintone-custom-validation-javascript/). To warn about a value as soon as it is typed, before **Save**, see [How to Validate a Kintone Field as Soon as It Changes](/kintone/kintone-validate-field-on-change/).

Records saved through the REST API, by a CSV import, or by [a bulk update button](/kintone/kintone-bulk-update-records-list-view/) don't run these events, so no question is asked.

**References**

1. [Record Create Save Submit event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/create/create-submit-event/)
2. [Record Details Process Proceed event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/detail/detail-process-proceed-event/)
3. [Record Details Delete event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/detail/detail-delete-submit-event/)
4. [Record List Delete event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/idx/index-delete-submit-event/)
5. [Window: confirm() method – MDN](https://developer.mozilla.org/en-US/docs/Web/API/Window/confirm)
