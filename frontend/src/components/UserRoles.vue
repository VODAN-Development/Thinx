<template>
  <details class="card user-roles" @toggle="load">
    <summary class="card-header">👥 Users and roles</summary>
    <p class="help-text">
      A repository administrator uploads data, but only through their own connections. New users register
      on the login page and start as researcher. A changed role shows after the user logs in again.
    </p>
    <div v-if="message" :class="['alert', messageType]">{{ message }}</div>
    <table v-if="users.length">
      <thead>
        <tr><th>User</th><th>Role</th></tr>
      </thead>
      <tbody>
        <tr v-for="user in users" :key="user.id">
          <td>{{ user.username }}</td>
          <td>
            <select
              :value="roleOf(user)"
              :aria-label="'Role of ' + user.username"
              :disabled="saving || user.id === ownId"
              @change="change(user, $event.target)"
            >
              <option v-for="(label, role) in roles" :key="role" :value="role">{{ label }}</option>
            </select>
          </td>
        </tr>
      </tbody>
    </table>
  </details>
</template>

<script>
import api from '../services/api'
import { authState } from '../services/auth'

export default {
  name: 'UserRoles',

  data() {
    return {
      users: [],
      saving: false,
      message: '',
      messageType: 'success',
      roles: {
        researcher: 'Researcher (reads own connections)',
        repository: 'Repository administrator (own connections)',
        admin: 'Administrator (everything)'
      }
    }
  },

  computed: {
    ownId() {
      return authState.user?.id
    }
  },

  methods: {
    roleOf(user) {
      if (user.is_admin) return 'admin'
      return user.is_repository_admin ? 'repository' : 'researcher'
    },

    show(text, type) {
      this.message = text
      this.messageType = type
    },

    async load(event) {
      if (event && !event.target.open) return
      try {
        this.users = (await api.getUsers()).users
      } catch (error) {
        this.show('The users could not be loaded.', 'error')
      }
    },

    async change(user, select) {
      const role = select.value
      if (role === 'admin' && !confirm(`Make ${user.username} an administrator? They will see all connections.`)) {
        select.value = this.roleOf(user)
        return
      }
      this.saving = true
      try {
        await api.setUserRole(user.id, role)
        this.show(`${user.username} is now: ${this.roles[role]}`, 'success')
      } catch (error) {
        this.show(error.response?.data?.error || 'The role could not be changed.', 'error')
        select.value = this.roleOf(user)
      } finally {
        this.saving = false
      }
      await this.load()
    }
  }
}
</script>

<style scoped>
.user-roles {
  margin-top: 1.5rem;
}

.user-roles summary {
  cursor: pointer;
}

.help-text {
  font-size: 0.875rem;
  color: #6c757d;
  margin-bottom: 1rem;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th,
td {
  border: 1px solid #dee2e6;
  padding: 0.5rem 0.75rem;
  text-align: left;
}

select {
  width: 100%;
  padding: 0.4rem;
}
</style>
