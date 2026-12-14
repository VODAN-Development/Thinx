<template>
  <details class="encrypted-values" @toggle="opened">
    <summary><i class="fas fa-lock"></i> Encrypted values</summary>
    <p class="help-text">
      Trafficker names, case numbers, interview places, unrecognised text and unmapped columns are stored
      encrypted. They are readable only with the data key of this connection, also for administrators.
      The key stays in this page and is forgotten when you leave it.
    </p>
    <form class="key-row" @submit.prevent="load(0)">
      <input
        v-model="dataKey"
        type="password"
        autocomplete="off"
        spellcheck="false"
        aria-label="Data key"
        placeholder="Data key (more than one: separate with spaces)"
      />
      <button type="submit" class="btn btn-primary" :disabled="loading">
        {{ dataKey.trim() ? 'Show values' : 'List without key' }}
      </button>
    </form>
    <div v-if="error" class="alert error" role="alert">{{ error }}</div>
    <p v-if="notes.length" class="help-text">{{ notes.join(' ') }}</p>
    <table v-if="rows.length" class="data-table">
      <thead>
        <tr><th>Incident</th><th>Field</th><th>Value</th></tr>
      </thead>
      <tbody>
        <tr v-for="(row, index) in rows" :key="index">
          <td>{{ shortName(row.incident || row.record) }}</td>
          <td>{{ fieldName(row) }}</td>
          <td>{{ shownValue(row.value) }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else-if="loaded && !error" class="help-text">This repository holds no encrypted values.</p>
    <div v-if="rows.length || offset" class="pagination">
      <button class="btn btn-secondary" :disabled="offset === 0 || loading" @click="load(offset - limit)">Previous</button>
      <button class="btn btn-secondary" :disabled="rows.length < limit || loading" @click="load(offset + limit)">Next</button>
    </div>
  </details>
</template>

<script>
import api from '../services/api'

const FIELDS = {
  alias: 'Trafficker',
  traffickerRaw: 'Trafficker, as written',
  caseNumber: 'Case number',
  interviewLocation: 'Interview place',
  rawDate: 'Date, as written',
  rawIncidentCharacteristic: 'Incident characteristic, as written',
  currencyRaw: 'Currency, as written',
  amountRaw: 'Ransom amount, as written'
}
const SHOWN = {
  '<encrypted>': '🔒 encrypted',
  '<unreadable>': '⚠ not readable with this key',
  '<restricted>': '⛔ not allowed for your account'
}

export default {
  name: 'EncryptedValues',

  props: {
    connectionId: { type: String, required: true }
  },

  data() {
    return { dataKey: '', rows: [], offset: 0, limit: 50, loading: false, loaded: false, error: '' }
  },

  computed: {
    notes() {
      const values = new Set(this.rows.map(row => row.value))
      const notes = []
      if (values.has('<unreadable>')) notes.push('Some values were encrypted with another key.')
      if (values.has('<restricted>')) notes.push('Your account may not see these values; ask an administrator.')
      return notes
    }
  },

  watch: {
    connectionId() {
      this.dataKey = ''
      this.rows = []
      this.loaded = false
    }
  },

  methods: {
    opened(event) {
      if (event.target.open && !this.loaded) this.load(0)
    },

    async load(offset) {
      this.loading = true
      this.error = ''
      try {
        const response = await api.getEncryptedValues(this.connectionId, this.dataKey, this.limit, offset)
        this.rows = response.values
        this.offset = offset
        this.loaded = true
      } catch (error) {
        this.error = error.response?.data?.error || 'The encrypted values could not be loaded.'
      } finally {
        this.loading = false
      }
    },

    shortName(uri) {
      const text = String(uri || '').replace(/^<(.+)>$/, '$1')
      return text.split(/[#/]/).pop() || 'N/A'
    },

    plain(value) {
      return String(value || '').replace(/\^\^<[^>]+>$/, '').replace(/^"(.*)"$/s, '$1')
    },

    fieldName(row) {
      if (row.heading) return 'Column: ' + this.plain(row.heading)
      const name = this.shortName(row.field)
      return FIELDS[name] || name
    },

    shownValue(value) {
      return SHOWN[value] || value
    }
  }
}
</script>

<style scoped>
.encrypted-values {
  margin: 1.5rem 2rem 2rem;
  padding: 1rem;
  background: #f8f9fa;
  border-radius: 8px;
}

.encrypted-values summary {
  cursor: pointer;
  font-weight: 600;
}

.help-text {
  font-size: 0.875rem;
  color: #6c757d;
  margin: 0.75rem 0;
}

.key-row {
  display: flex;
  gap: 0.75rem;
  margin-bottom: 1rem;
}

.key-row input {
  flex: 1;
  padding: 0.5rem;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
}

.data-table th,
.data-table td {
  border: 1px solid #dee2e6;
  padding: 0.5rem 0.75rem;
  text-align: left;
  overflow-wrap: anywhere;
}

.pagination {
  display: flex;
  gap: 1rem;
  margin-top: 1rem;
}
</style>
