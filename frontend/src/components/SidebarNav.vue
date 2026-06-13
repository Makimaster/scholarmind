<template>
  <aside class="sidebar">
    <div class="sidebar-header">
      <h2>文渊 · ScholarMind</h2>
    </div>
    <nav class="nav-menu" aria-label="主导航">
      <router-link to="/library" class="nav-item" exact-active-class="active">
        <svg class="nav-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="2" y="2" width="5" height="12" rx="0.75"/>
          <rect x="9" y="2" width="5" height="12" rx="0.75"/>
          <line x1="4" y1="5" x2="5.5" y2="5"/>
          <line x1="4" y1="8" x2="5.5" y2="8"/>
          <line x1="11" y1="5" x2="12.5" y2="5"/>
          <line x1="11" y1="8" x2="12.5" y2="8"/>
        </svg>
        论文文献库
      </router-link>
      <router-link to="/chat" class="nav-item" exact-active-class="active">
        <svg class="nav-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M2 3.5A1.5 1.5 0 013.5 2h9A1.5 1.5 0 0114 3.5v6A1.5 1.5 0 0112.5 11H8.5l-3 2.5V11H3.5A1.5 1.5 0 012 9.5v-6z"/>
        </svg>
        文献对话调研
      </router-link>
      <router-link to="/observability" class="nav-item" exact-active-class="active">
        <svg class="nav-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <line x1="2" y1="13" x2="2" y2="9"/>
          <line x1="5.5" y1="13" x2="5.5" y2="5"/>
          <line x1="9" y1="13" x2="9" y2="7"/>
          <line x1="12.5" y1="13" x2="12.5" y2="3"/>
          <line x1="1" y1="13.5" x2="15" y2="13.5" stroke-width="1.25"/>
        </svg>
        系统可观测页
      </router-link>
      <router-link to="/settings" class="nav-item" exact-active-class="active">
        <svg class="nav-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" aria-hidden="true">
          <line x1="2" y1="5" x2="14" y2="5"/>
          <line x1="2" y1="11" x2="14" y2="11"/>
          <circle cx="5.5" cy="5" r="1.75" fill="currentColor" stroke="none"/>
          <circle cx="10.5" cy="11" r="1.75" fill="currentColor" stroke="none"/>
        </svg>
        系统配置中心
      </router-link>
    </nav>
    <div class="sidebar-footer">
      <button class="logout-btn" @click="authStore.logout">退出登录</button>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { useAuthStore } from '../stores/auth';
const authStore = useAuthStore();
</script>

<style scoped>
.sidebar {
  width: 260px;
  background: #0f3d24;
  color: #fff;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.sidebar-header {
  padding: 30px 24px;
  border-bottom: 1px solid rgba(255,255,255,.1);
}
.sidebar-header h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  background: linear-gradient(135deg, #a2f26d, #fff);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}
.nav-menu {
  flex: 1;
  padding: 24px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px;
  color: rgba(255,255,255,.72);
  text-decoration: none;
  font-weight: 700;
  font-size: 14px;
  border-radius: 8px;
  transition: background 0.15s, color 0.15s;
}
.nav-item:hover, .nav-item.active {
  color: #fff;
  background: rgba(255,255,255,.12);
}
.nav-item.active .nav-icon {
  opacity: 1;
}
.nav-icon {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  opacity: 0.78;
  transition: opacity 0.15s;
}
.nav-item:hover .nav-icon,
.nav-item.active .nav-icon {
  opacity: 1;
}
.sidebar-footer {
  padding: 24px 16px;
  border-top: 1px solid rgba(255,255,255,.1);
}
.logout-btn {
  width: 100%;
  padding: 10px;
  background: transparent;
  color: rgba(255,255,255,.7);
  border: 1px solid rgba(255,255,255,.2);
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  transition: background 0.15s, color 0.15s;
}
.logout-btn:hover {
  background: rgba(255,255,255,.08);
  color: #fff;
}
.logout-btn:focus-visible {
  outline: 3px solid rgba(162,242,109,.75);
  outline-offset: 2px;
}

@media (max-width: 900px) {
  .sidebar {
    width: 100%;
    min-height: auto;
  }
  .sidebar-header {
    padding: 18px 20px;
  }
  .nav-menu {
    flex-direction: row;
    overflow-x: auto;
    padding: 12px;
    gap: 6px;
  }
  .nav-item {
    font-size: 12px;
    padding: 8px 12px;
    white-space: nowrap;
  }
  .sidebar-footer {
    display: none;
  }
}
</style>
