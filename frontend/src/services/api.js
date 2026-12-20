/**
 * API Service for communicating with Flask backend
 */

import axios from 'axios'
import { authState, clearSession, hasValidSession } from './auth'

// Same origin by default: Caddy serves the app and forwards /api to the backend (D-S6).
// Set VITE_API_URL only when the API runs on a different address.
export const API_BASE_URL = import.meta.env.VITE_API_URL || ''

// Create axios instance with default config
const apiClient = axios.create({
  baseURL: `${API_BASE_URL}/api`,
  headers: {
    'Content-Type': 'application/json'
  },
  // Authentication travels as a Bearer token in the Authorization header (D-S2, D-A1),
  // added by the request interceptor below; no cookie is needed.
  timeout: 150000  // Increased to 150 seconds for AI operations
})

// Request interceptor for logging (development only)
apiClient.interceptors.request.use(
  config => {
    if (hasValidSession()) {
      config.headers.set('Authorization', `Bearer ${authState.accessToken}`)
    }
    if (import.meta.env.MODE === 'development') {
      console.log(`API Request: ${config.method.toUpperCase()} ${config.url}`)
    }
    return config
  },
  error => {
    return Promise.reject(error)
  }
)

// Response interceptor for error handling
apiClient.interceptors.response.use(
  response => {
    return response
  },
  error => {
    // The session expired or was never established: send the user back to the
    // login screen instead of showing an empty page full of failed requests.
    // Only log errors in development mode
    if (import.meta.env.MODE === 'development') {
      if (error.response) {
        console.error('API Error:', error.response.data)
      } else if (error.request) {
        console.error('API Error: No response from server')
      } else {
        console.error('API Error:', error.message)
      }
    }
    // A 401 from a protected endpoint means the current session is not valid.
    // A 401 on /login is just a failed login attempt.
    if (error.response?.status === 401 &&
      !['/login', '/register'].includes(error.config?.url)) {
    clearSession()
    if (window.location.pathname !== '/login') {
      window.location.replace('/login')
    }
}
    return Promise.reject(error)
  }
)

export default {
  async login(username, password) {
    const response = await apiClient.post('/login', { username, password })
    return response.data
  },

  async register(username, password) {
    const response = await apiClient.post('/register', { username, password })
    return response.data
  },

  // Ali begin: User roles: read and changed by an administrator
  async getUsers() {
    const response = await apiClient.get('/admin/users')
    return response.data
  },

  async setUserRole(id, role) {
    const response = await apiClient.put(`/admin/users/${id}`, {
      is_admin: role === 'admin',
      is_repository_admin: role === 'repository'
    })
    return response.data
  },
  // Ali end: User roles

  // Connection management
  async getConnections() {
    // The backend determines the owner from the authenticated token.
    const response = await apiClient.get('/connections')
    return response.data
  },

  async getConnection(id) {
    const response = await apiClient.get(`/connections/${id}`)
    return response.data
  },

  async createConnection(connectionData) {
    const response = await apiClient.post('/connections', connectionData)
    return response.data
  },

  async updateConnection(id, connectionData) {
    const response = await apiClient.put(`/connections/${id}`, connectionData)
    return response.data
  },

  async deleteConnection(id) {
    const response = await apiClient.delete(`/connections/${id}`)
    return response.data
  },

  // Ali begin: Dataset details: read and confirmed for a connection, the backend writes the files
  async getIngestionDetails(id) {
    const response = await apiClient.get(`/connections/${id}/ingestion-details`)
    return response.data
  },

  async showDataKey(id) {
    const response = await apiClient.post(`/connections/${id}/data-key`)
    return response.data
  },

  async confirmIngestionDetails(id, details, decisionRecordId, approveTarget = false) {
    const response = await apiClient.put(`/connections/${id}/ingestion-details`, {
      details,
      decision_record_id: decisionRecordId,
      approve_target: approveTarget
    })
    return response.data
  },
  // Ali end: Dataset details

  async activateConnection(id) {
    const response = await apiClient.post(`/connections/${id}/activate`)
    return response.data
  },

  async getActiveConnection() {
    const response = await apiClient.get('/connections/active')
    return response.data
  },

  // Data operations
  async getData(connectionId = null, limit = 100, offset = 0) {
    const params = { limit, offset }
    if (connectionId) {
      params.connection_id = connectionId
    }
    const response = await apiClient.get('/data', { params })
    return response.data
  },

  async executeQuery(query, connectionId = null) {
    const response = await apiClient.post('/query', {
      query,
      connection_id: connectionId
    })
    return response.data
  },

  // Ali begin: Encrypted values: the entered data key goes in the request body, never in the address
  async getEncryptedValues(connectionId, dataKey, limit = 50, offset = 0) {
    const response = await apiClient.post('/encrypted-values', {
      connection_id: connectionId,
      data_key: dataKey.trim() || null,
      limit,
      offset
    })
    return response.data
  },
  // Ali end: Encrypted values

  async getStatistics(connectionId = null) {
    const params = connectionId ? { connection_id: connectionId } : {}
    const response = await apiClient.get('/statistics', { params })
    return response.data
  },

  // Ontology
  async getOntology() {
    const response = await apiClient.get('/ontology')
    return response.data
  },

  // Schema
  async getSchema() {
    const response = await apiClient.get('/schema')
    return response.data
  },

  // AI Features
  async checkAiStatus() {
    const response = await apiClient.get('/ai-status')
    return response.data
  },

  async getFileColumns() {
    const response = await apiClient.get('/file-columns')
    return response.data
  },

  async getAiModels() {
    const response = await apiClient.get('/ai-models')
    return response.data
  },

  async pullModel(modelName) {
    const response = await apiClient.post('/pull-model', { model: modelName })
    return response.data
  },

  async suggestMapping(request, signal = null) {
  const config = signal ? { signal } : {}
  const response = await apiClient.post('/suggest-mapping', request, config)
  return response.data
},
  async applyMapping(request) {
  const response = await apiClient.post('/apply-mapping', request)
  return response.data
},


  async getDataPreview() {
    const response = await apiClient.get('/data-preview')
    return response.data
  },

  async transformColumn(column, transformType, options = {}) {
    const response = await apiClient.post('/transform-column', {
      column,
      transform_type: transformType,
      options
    })
    return response.data
  },

  // File operations
  async uploadFile(file) {
    const formData = new FormData()
    formData.append('file', file)

    const response = await apiClient.post('/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    })
    return response.data
  },

  // Validation
  async validateData() {
    const response = await apiClient.post('/validate')
    return response.data
  },

  // Run notebook
  async runNotebook(notebook) {
    const response = await apiClient.post('/run-notebook', { notebook })
    return response.data
  },

  // Push to AllegroGraph
  async suggestValueReview(connectionId, decisionRecordId) {
    const response = await apiClient.post('/value-review/suggest', {
      connection_id: connectionId,
      decision_record_id: decisionRecordId
    }, { timeout: 600000 })
    return response.data
  },

  async approveValueReview(connectionId, decisionRecordId, reviewId, decisions) {
    const response = await apiClient.post('/value-review/approve', {
      connection_id: connectionId,
      decision_record_id: decisionRecordId,
      review_id: reviewId,
      decisions
    })
    return response.data
  },

  async pushToAllegroGraph(connectionId, decisionRecordId, valueDecisionRecordId = null) {
    const response = await apiClient.post('/push-to-allegrograph', {
      connection_id: connectionId,
      decision_record_id: decisionRecordId,
      value_decision_record_id: valueDecisionRecordId
    // Ali begin: Push wait: room for the server's checks and uploads, each allowed up to 5 minutes
    }, { timeout: 30 * 60 * 1000 })
    // Ali end: Push wait
    return response.data
  },

  // Health check
  async healthCheck() {
    const response = await apiClient.get('/health')
    return response.data
  },

  // FAIR Data Point
  async getFairDataPointInfo() {
    const response = await apiClient.get('/fair/info')
    return response.data
  },

  async getFairCatalogs() {
    const response = await apiClient.get('/fair/catalogs')
    return response.data
  },

  async getFairCatalogDetails(catalogId) {
    // URL encode the catalog ID
    const encodedId = encodeURIComponent(catalogId)
    const response = await apiClient.get(`/fair/catalogs/${encodedId}`)
    return response.data
  }
}