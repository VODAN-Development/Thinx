<template>
  <div class="connection-form">
    <div class="form-header">
      <h3>{{ isEdit ? '✏️ Edit Connection' : '➕ Add New Database Connection' }}</h3>
      <p class="form-description">
        Enter your AllegroGraph database credentials. If you don't have these, contact your system administrator.
      </p>
    </div>

    <!-- Catalog Metadata Info -->
    <div v-if="catalogMetadata" class="catalog-info">
      <div class="info-header">
        📚 Selected Catalog Information
      </div>
      <div class="info-grid">
        <div class="info-item">
          <strong>Catalog:</strong> {{ catalogMetadata.catalog_title }}
        </div>
        <div class="info-item">
          <strong>Publisher:</strong> {{ catalogMetadata.catalog_publisher }}
        </div>
        <div class="info-item">
          <strong>Contact:</strong> {{ catalogMetadata.catalog_contact }}
        </div>
        <div class="info-item">
          <strong>Datasets:</strong> {{ catalogMetadata.dataset_count }}
        </div>
      </div>
      <p class="catalog-note">
        <strong>Note:</strong> Please provide AllegroGraph credentials to access this catalog's data.
      </p>
    </div>
    
    <form @submit.prevent="handleSubmit">
      <div class="form-group">
        <label for="name">
          Connection Name *
          <span class="label-help" title="A friendly name to identify this connection">ℹ️</span>
        </label>
        <input
          id="name"
          v-model="formData.name"
          type="text"
          placeholder="e.g., Main Research Database"
          required
        />
        <small class="help-text">Choose a descriptive name to identify this database</small>
      </div>

      <div class="form-row">
        <div class="form-group">
          <label for="host">
            Server Address *
            <span class="label-help" title="The hostname or IP address of the AllegroGraph server">ℹ️</span>
          </label>
          <input
            id="host"
            v-model="formData.host"
            type="text"
            placeholder="e.g., allegrograph or 192.168.1.100"
            required
          />
          <small class="help-text">Hostname (e.g., "allegrograph") or IP address</small>
        </div>

        <div class="form-group">
          <label for="port">
            Port *
            <span class="label-help" title="Usually 10035 for AllegroGraph">ℹ️</span>
          </label>
          <input
            id="port"
            v-model.number="formData.port"
            type="number"
            placeholder="10035"
            required
            min="1"
            max="65535"
          />
          <small class="help-text">Default: 10035</small>
        </div>
      </div>

      <div class="form-group">
        <label for="repository">
          Repository Name *
          <span class="label-help" title="The name of the AllegroGraph repository to connect to">ℹ️</span>
        </label>
        <input
          id="repository"
          v-model="formData.repository"
          type="text"
          placeholder="e.g., humantrafficking"
          required
        />
        <small class="help-text">The repository must exist in AllegroGraph</small>
      </div>

      <div class="form-row">
        <div class="form-group">
          <label for="username">
            Username *
            <span class="label-help" title="Your AllegroGraph username">ℹ️</span>
          </label>
          <input
            id="username"
            v-model="formData.username"
            type="text"
            placeholder="AllegroGraph username"
            required
            autocomplete="username"
          />
        </div>

        <div class="form-group">
          <label for="password">
            Password *
            <span class="label-help" title="Your AllegroGraph password">ℹ️</span>
          </label>
          <input
            id="password"
            v-model="formData.password"
            type="password"
            placeholder="AllegroGraph password"
            required
            autocomplete="current-password"
          />
        </div>
      </div>

      <div class="form-group">
        <div class="checkbox-wrapper">
          <label class="checkbox-label">
            <input
              v-model="formData.test_connection"
              type="checkbox"
            />
            <span class="checkbox-text">Test connection before saving</span>
          </label>
          <small class="help-text">
            <i class="fas fa-info-circle"></i>
            Recommended: Verifies that the connection works. Uncheck only if the database is temporarily unavailable.
          </small>
        </div>
      </div>

      <!-- Ali begin: Data key: one per connection, shown to be passed on or pasted when received -->
      <div v-if="canIngest" class="form-group">
        <label for="dataKey">Data key</label>
        <input
          id="dataKey"
          v-model="dataKey"
          type="text"
          autocomplete="off"
          spellcheck="false"
          :placeholder="isEdit ? 'Paste another key to replace the current one' : 'Leave empty to create a new key'"
        />
        <small class="help-text">
          Encrypts the sensitive values in this repository, and nobody reads them without it, administrators
          included. If someone else uploaded the data, paste the key you received from them.
        </small>
        <button v-if="isEdit && !shownKey && !connection.data_key_shown" type="button" class="secondary key-button" @click="showKey">Show data key once</button>
        <small v-else-if="isEdit && !shownKey" class="help-text">The data key was shown before and is not shown again.</small>
        <div v-if="shownKey" class="shown-key">
          <!-- Ali begin: Copy button: puts the shown key on the clipboard -->
          <div class="key-line">
            <code ref="keyText">{{ shownKey }}</code>
            <button type="button" class="secondary copy-button" @click="copyKey">
              <i :class="copied ? 'fas fa-check' : 'fas fa-copy'"></i> {{ copied ? 'Copied' : 'Copy' }}
            </button>
          </div>
          <!-- Ali end: Copy button -->
          <small class="help-text">
            Save it now, in a password manager for example: it is not shown again. Pass it on only to whoever may
            read this data, and not together with the AllegroGraph password.
          </small>
        </div>
        <small v-if="keyError" class="help-text">{{ keyError }}</small>
      </div>
      <!-- Ali end: Data key -->

      <!-- Ali begin: Dataset details: optional here, confirmed at Step 5 -->
      <details v-if="canIngest" class="details-section" :open="isEdit">
        <summary>Dataset details (optional now, confirmed at Step 5)</summary>
        <p v-if="detailsError" class="help-text">{{ detailsError }}</p>
        <DatasetDetails v-else v-model="datasetDetails" :disabled="detailsLoading" />
      </details>
      <!-- Ali end: Dataset details -->

      <div class="form-actions">
        <button type="button" class="secondary" @click="$emit('cancel')">
          <i class="fas fa-times"></i> Cancel
        </button>
        <button type="submit" class="primary" :disabled="detailsLoading">
          <i class="fas fa-save"></i> {{ isEdit ? 'Update' : 'Save' }} Connection
        </button>
      </div>
    </form>
  </div>
</template>

<script>
import api from '../services/api'
import { mayIngest } from '../services/auth'
import DatasetDetails, { emptyDetails } from './DatasetDetails.vue'

export default {
  name: 'ConnectionForm',

  components: {
    DatasetDetails
  },

  props: {
    connection: {
      type: Object,
      default: null
    },
    catalogMetadata: {
      type: Object,
      default: null
    }
  },

  emits: ['save', 'cancel'],

  data() {
    return {
      dataKey: '',
      shownKey: '',
      copied: false,
      keyError: '',
      datasetDetails: emptyDetails(),
      detailsLoading: false,
      detailsError: '',
      formData: {
        name: '',
        host: '',
        port: 10035,
        repository: '',
        username: '',
        password: '',
        test_connection: false,
        type: 'allegrograph'
      }
    }
  },

  computed: {
    isEdit() {
      return this.connection !== null
    },
    canIngest() {
      return mayIngest()
    }
  },

  mounted() {
    if (this.connection) {
      this.formData = { ...this.connection }
      this.loadDetails()
    } else if (this.catalogMetadata) {
      // Pre-fill connection name from catalog
      this.formData.name = this.catalogMetadata.catalog_title || ''
    }
  },

  methods: {
    // Stored details of the edited connection; on a failure they are left out of the save
    async loadDetails() {
      if (!this.canIngest) return
      this.detailsLoading = true
      try {
        const response = await api.getIngestionDetails(this.connection.id)
        this.datasetDetails = response.details
      } catch (error) {
        this.detailsError = 'The dataset details could not be loaded and stay unchanged.'
      } finally {
        this.detailsLoading = false
      }
    },

    // Clipboard API on HTTPS; the selection is copied where the browser refuses it
    async copyKey() {
      this.keyError = ''
      try {
        await navigator.clipboard.writeText(this.shownKey)
      } catch (error) {
        const range = document.createRange()
        range.selectNodeContents(this.$refs.keyText)
        const selection = window.getSelection()
        selection.removeAllRanges()
        selection.addRange(range)
        if (!document.execCommand('copy')) {
          this.keyError = 'Copying failed. The key is selected: press Ctrl+C.'
          return
        }
        selection.removeAllRanges()
      }
      this.copied = true
      setTimeout(() => { this.copied = false }, 3000)
    },

    async showKey() {
      this.keyError = ''
      if (!confirm('The data key is shown only this one time. Show it now?')) return
      try {
        this.shownKey = (await api.showDataKey(this.connection.id)).data_key
      } catch (error) {
        this.keyError = error.response?.data?.error || 'The data key could not be loaded.'
      }
    },

    handleSubmit() {
      // Merge catalog metadata with form data if available
      const dataToSave = { ...this.formData }
      if (this.canIngest && this.dataKey.trim()) {
        dataToSave.data_key = this.dataKey.trim()
      }
      if (this.canIngest && !this.detailsError) {
        dataToSave.ingestion_details = this.datasetDetails
      }
      
      if (this.catalogMetadata) {
        dataToSave.catalog_id = this.catalogMetadata.catalog_id
        dataToSave.catalog_title = this.catalogMetadata.catalog_title
        dataToSave.catalog_publisher = this.catalogMetadata.catalog_publisher
        dataToSave.catalog_contact = this.catalogMetadata.catalog_contact
        dataToSave.catalog_license = this.catalogMetadata.catalog_license
        dataToSave.catalog_themes = this.catalogMetadata.catalog_themes
        dataToSave.dataset_count = this.catalogMetadata.dataset_count
        dataToSave.description = this.catalogMetadata.description || this.formData.description
      }
      
      this.$emit('save', dataToSave)
    }
  }
}
</script>

<style scoped>
.connection-form {
  background-color: #f8f9fa;
  padding: 1.5rem;
  border-radius: 8px;
  margin-bottom: 1.5rem;
}

.connection-form h3 {
  margin-bottom: 1.5rem;
  color: #2c3e50;
}

.form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1rem;
}

.help-text {
  display: block;
  margin-top: 0.25rem;
  font-size: 0.875rem;
  color: #6c757d;
}

.form-actions {
  display: flex;
  gap: 1rem;
  justify-content: flex-end;
  margin-top: 1.5rem;
}

.key-button {
  margin-top: 0.5rem;
}

.key-line {
  display: flex;
  align-items: flex-start;
  gap: 0.5rem;
  margin-top: 0.5rem;
}

.copy-button {
  flex-shrink: 0;
}

.shown-key code {
  display: block;
  flex: 1;
  overflow-wrap: anywhere;
  user-select: all;
}

.details-section {
  margin-top: 1rem;
}

.details-section summary {
  cursor: pointer;
  font-weight: 600;
  margin-bottom: 1rem;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  cursor: pointer;
  font-weight: normal;
}

.checkbox-label input[type="checkbox"] {
  width: auto;
  margin: 0;
  cursor: pointer;
}

.catalog-info {
  background: #e8f5e9;
  border-left: 4px solid #4caf50;
  padding: 16px;
  margin-bottom: 20px;
  border-radius: 4px;
}

.info-header {
  font-weight: bold;
  margin-bottom: 12px;
  color: #2c3e50;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.info-item {
  font-size: 0.9rem;
}

.info-item strong {
  color: #333;
}

.catalog-note {
  font-size: 0.9rem;
  color: #555;
  font-style: italic;
  margin-top: 8px;
  margin-bottom: 0;
}

@media (max-width: 768px) {
  .form-row {
    grid-template-columns: 1fr;
  }
  
  .info-grid {
    grid-template-columns: 1fr;
  }
}
</style>
