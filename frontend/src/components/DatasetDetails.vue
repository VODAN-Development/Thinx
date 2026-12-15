<template>
  <fieldset class="dataset-details" :disabled="disabled">
    <div class="form-group">
      <label :for="uid + '-kind'">Kind of data{{ star }}</label>
      <select :id="uid + '-kind'" :value="kind" @change="setKind($event.target.value)">
        <option value="">-- Select --</option>
        <option value="real">Real research data</option>
        <option value="synthetic">Synthetic test data</option>
      </select>
    </div>

    <div v-for="field in fields" :key="field.name" class="form-group">
      <label :for="uid + '-' + field.name">{{ field.label }}{{ mark(field) }}</label>
      <input
        :id="uid + '-' + field.name"
        type="text"
        maxlength="200"
        :placeholder="field.placeholder"
        :value="modelValue[field.name]"
        @input="set(field.name, $event.target.value)"
      />
      <small class="help-text">{{ field.help }}</small>
    </div>

    <label class="review-choice">
      <input
        type="checkbox"
        :checked="modelValue.value_review_required"
        @change="set('value_review_required', $event.target.checked)"
      />
      <span>Review flagged values one by one before the upload (recommended)</span>
    </label>
  </fieldset>
</template>

<script>
let count = 0

// Empty details, the same shape as the backend returns
export function emptyDetails() {
  return {
    dataset_name: '',
    synthetic: null,
    owner: '',
    consent: '',
    purpose: '',
    value_review_required: true
  }
}

export default {
  name: 'DatasetDetails',

  props: {
    modelValue: { type: Object, required: true },
    required: { type: Boolean, default: false },
    disabled: { type: Boolean, default: false }
  },

  emits: ['update:modelValue'],

  data() {
    return {
      uid: `dataset-details-${++count}`,
      fields: [
        { name: 'dataset_name', label: 'Dataset name', placeholder: 'e.g., Interviews 2026', help: 'Keep the same name for later versions of the same dataset.' },
        { name: 'owner', label: 'Data owner', placeholder: 'Person or organisation responsible for the data', help: 'A name or a web address.' },
        { name: 'consent', label: 'Consent reference', placeholder: 'e.g., number or title of the consent form', help: 'Optional. Refer to the consent document (the document under which the interviewees agreed to the use of their data), if there is one. Never enter names or numbers of interviewees; this text is stored unencrypted.' },
        { name: 'purpose', label: 'Purpose', placeholder: 'What the data may be used for', help: 'Optional. As agreed in the consent.' }
      ]
    }
  },

  computed: {
    kind() {
      if (this.modelValue.synthetic === null) return ''
      return this.modelValue.synthetic ? 'synthetic' : 'real'
    },
    star() {
      return this.required ? ' *' : ''
    }
  },

  methods: {
    mark(field) {
      // Ali begin: Optional consent and purpose: never marked as required
      if (field.name === 'consent' || field.name === 'purpose') return ''
      // Ali end: Optional consent and purpose
      const needed = field.name === 'dataset_name' || this.modelValue.synthetic !== true
      return this.required && needed ? ' *' : ''
    },
    setKind(value) {
      this.set('synthetic', value === '' ? null : value === 'synthetic')
    },
    set(name, value) {
      this.$emit('update:modelValue', { ...this.modelValue, [name]: value })
    }
  }
}
</script>

<style scoped>
.dataset-details {
  border: none;
  margin: 0;
  padding: 0;
}

.help-text {
  display: block;
  margin-top: 0.25rem;
  font-size: 0.875rem;
  color: #6c757d;
}

.review-choice {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-weight: normal;
}

.review-choice input {
  width: auto;
  margin: 0;
}
</style>
