---
title: How to Clear Fields When a Kintone Record Is Duplicated
date: 2026-12-10
category: kintone
tags: [Forms]
slug: kintone-clear-fields-on-duplicate
description: Use the reuse flag in the Kintone create show event to clear or reset fields, such as an invoice number or a due date, when someone duplicates a record.
---

You want people to use **Duplicate** to save time, but some values should not be copied, for example an `Invoice_no`, a `Paid_date` or a `Notes` field about the old record. Kintone only leaves out a few things on its own, such as the record number, the status and attachments. Every other field is copied, and it is easy to save the new record with old values still in it. To empty those fields, you have to check for a duplicate in the create screen's `show` event with JavaScript.

## Clear the fields on a duplicated record

```js
(() => {
  'use strict';

  const FIELDS_TO_CLEAR = ['Invoice_no', 'Paid_date', 'Notes', 'Approver'];

  kintone.events.on('app.record.create.show', (event) => {
    if (!event.reuse) {
      return event;
    }

    FIELDS_TO_CLEAR.forEach((code) => {
      const field = event.record[code];
      if (Array.isArray(field.value)) {
        field.value = [];
      } else if (field.type === 'RADIO_BUTTON') {
        field.value = '';
      } else {
        field.value = null;
      }
    });
    return event;
  });
})();
```

To set it up:

1. Change `FIELDS_TO_CLEAR` to the field codes of the fields that should start empty.
2. [Upload the file](/kintone/kintone-upload-javascript-css/).
3. Open a record, click the **Duplicate** icon, and check that the fields are empty.

`app.record.create.show` runs when the new record form opens. It runs for a normal new record and for a duplicate. `event.reuse` is `true` only when the form was opened from the **Duplicate** icon, so the handler returns early for a normal new record and leaves its default values alone.

`event.record` holds the values that were copied. Changing a field's `value` and returning the event shows the new value on the form, before anyone starts typing.

The empty value depends on the field type:

- Check box, Multi-choice and User, Department and Group selection fields hold a list, so they take `[]`.
- A Radio button field always has a choice. Setting it to `''` puts back its default choice.
- Text, Number, Date, Date and time, and Drop-down fields take `null`.

## Set new values instead of empty ones

Some fields should get a fresh value, not an empty one. For example, a duplicated invoice should have today's date and start again as `Draft`:

```js
kintone.events.on('app.record.create.show', (event) => {
  if (!event.reuse) {
    return event;
  }

  const now = new Date();
  const today = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-');

  event.record.Invoice_date.value = today;
  event.record.Payment_state.value = 'Draft';
  return event;
});
```

A Date field takes a `YYYY-MM-DD` string. The date is built from the parts of `now` instead of `toISOString()`, because `toISOString()` uses UTC and can give yesterday's or tomorrow's date. A Drop-down value must be one of the choices in the field's settings.

## Clear a copied Lookup

A Lookup field and the fields it copies into can't be set through `value` in this event. To empty them, set `lookup` to `'CLEAR'`:

```js
event.record.Customer_lookup.lookup = 'CLEAR';
```

This empties the Lookup field and every field filled in by its field mappings. To run the lookup with a new key instead, set the key in `value` and `lookup` to `true`.

## Fields Kintone already leaves out

Kintone does not copy the record number, Created by, Updated by, the created and updated times, Attachment fields, the status and assignee, comments or history. It also leaves a field empty when the person who duplicates the record has no permission to edit it. You don't need to clear any of these.

Calculated fields can't be changed in this event either, but they work themselves out again from the other fields.

## Things to keep in mind

The file only runs on the desktop form. The mobile view needs the same code with `mobile.app.record.create.show`.

Clearing a field on the form is not the same as making it required. If someone must fill in a new `Invoice_no` before saving, turn on **Required field** in its settings, or [add a check when the record is saved](/kintone/kintone-custom-validation-javascript/).

To fill a field from another field after the form opens, see [How to Auto-Fill a Kintone Field When Another Field Changes](/kintone/kintone-auto-fill-field-on-change/).

**References**

1. [Record Create Show event – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/create/create-show-event/)
2. [Event Object Actions – Kintone Developer Program](https://kintone.dev/en/docs/kintone/js-api/events/event-object-actions/)
3. [Field Types – Kintone Developer Program](https://kintone.dev/en/docs/kintone/overview/field-types/)
4. [Duplicate Records – Kintone Help](https://cn.kintone.help/k/en/app/using_app/record_duplicate)
