import api from './api'

const PER_PAGE = 100 // the most the server returns at once

/** Every project of the user, newest first. The server sends them in pages. */
export const fetchAllProjects = async ({ includeTasks }) => {
  const getPage = (page) => api.get('/api/projects', { params: { page, per_page: PER_PAGE, include_tasks: includeTasks } })
  const first = await getPage(1)
  const projects = [...(first.data.projects || [])]
  for (let page = 2; page <= (first.data.pages || 1); page++) {
    projects.push(...((await getPage(page)).data.projects || []))
  }
  return projects
}
