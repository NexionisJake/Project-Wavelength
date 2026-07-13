import { NextRequest, NextResponse } from 'next/server';
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';
import { Readable } from 'stream';

const s3Client = new S3Client({
  endpoint: 'http://127.0.0.1:9000',
  region: 'us-east-1',
  credentials: {
    accessKeyId: 'minioadmin',
    secretAccessKey: 'minioadmin'
  },
  forcePathStyle: true
});

async function streamToString(stream: Readable): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: any[] = [];
    stream.on('data', (chunk) => chunks.push(chunk));
    stream.on('error', reject);
    stream.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
  });
}

export async function GET(request: NextRequest) {
  const searchParams = request.nextUrl.searchParams;
  const ref = searchParams.get('ref');
  
  if (!ref || !ref.startsWith('minio://')) {
    return new NextResponse('Invalid reference format. Must start with minio://', { status: 400 });
  }

  // Parse minio://bucket/key
  const path = ref.replace('minio://', '');
  const slashIndex = path.indexOf('/');
  
  if (slashIndex === -1) {
    return new NextResponse('Invalid reference path', { status: 400 });
  }

  const bucket = path.substring(0, slashIndex);
  const key = path.substring(slashIndex + 1);

  try {
    const command = new GetObjectCommand({
      Bucket: bucket,
      Key: key
    });
    
    const response = await s3Client.send(command);
    if (!response.Body) {
      return new NextResponse('Empty response body', { status: 404 });
    }
    
    const text = await streamToString(response.Body as Readable);
    return new NextResponse(text, {
      headers: {
        'Content-Type': 'text/plain',
        'Cache-Control': 'public, max-age=31536000'
      }
    });
  } catch (error) {
    console.error('Failed to fetch from S3:', error);
    return new NextResponse('Failed to fetch object', { status: 500 });
  }
}
