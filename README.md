# Traffic Dashboard

A full-stack traffic analytics dashboard with a Next.js frontend and FastAPI backend.

## Architecture

- **Frontend**: Next.js 15 with TypeScript, Tailwind CSS, and shadcn/ui components
- **Backend**: FastAPI with Python for traffic analytics processing
- **Deployment**: Fully containerized with Docker and Docker Compose

## Quick Start with Docker

### Prerequisites

- Docker
- Docker Compose

### Running the Application

1. Clone the repository and switch to the docker branch:

2. Build and start all services:
```bash
docker-compose up --build
```

3. Access the application:
- Frontend: http://localhost:3000
- Backend API: http://localhost:8000
- API Documentation: http://localhost:8000/docs

### Docker Commands

```bash
# Build and start in detached mode
docker-compose up -d --build

# View logs
docker-compose logs -f

# Stop all services
docker-compose down

# Rebuild specific service
docker-compose build frontend
docker-compose build backend

# Start specific service
docker-compose up frontend
docker-compose up backend
```

## Development

### Local Development (without Docker)

#### Backend Setup

1. Navigate to backend directory:
```bash
cd backend
```

2. Create virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

4. Run the backend:
```bash
python central_server.py
```

#### Frontend Setup

1. Navigate to frontend directory:
```bash
cd frontend
```

2. Install dependencies:
```bash
npm install
# or
pnpm install
```

3. Run the development server:
```bash
npm run dev
# or
pnpm dev
```

## Environment Variables

### Backend (.env)
```
MICROSERVICE_URL=http://localhost:8000
CENTRAL_SERVER_PORT=9000
```

### Frontend
```
NEXT_PUBLIC_API_URL=http://localhost:8000
```


## API Endpoints

- `GET /count` - Get traffic analytics data
- `GET /health` - Health check for monitoring
- `GET /docs` - Interactive API documentation

## Troubleshooting

### Common Issues

1. **Port conflicts**: Ensure ports 3000 and 8000 are available
2. **Permission issues**: Check file permissions in mounted volumes
3. **Build failures**: Clear Docker cache with `docker system prune`

### Checking Service Health

```bash
# Check backend health
curl http://localhost:8000/health

# Check frontend status
curl http://localhost:3000

# View container logs
docker-compose logs backend
docker-compose logs frontend
```

