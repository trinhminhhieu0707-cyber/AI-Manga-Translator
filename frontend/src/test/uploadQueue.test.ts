import { describe, it, expect, beforeEach } from 'vitest';
import { useUploadQueueStore } from '@/stores/uploadQueueStore';

describe('useUploadQueueStore', () => {
  beforeEach(() => {
    useUploadQueueStore.getState().clearQueue();
  });

  it('adds files and marks valid vs invalid items correctly', () => {
    const validFile = new File(['image data'], 'page1.png', { type: 'image/png' });
    const invalidFile = new File(['text'], 'story.txt', { type: 'text/plain' });

    useUploadQueueStore.getState().addFiles([validFile, invalidFile]);

    const items = useUploadQueueStore.getState().items;
    expect(items.length).toBe(2);

    const validItem = items.find((i) => i.file.name === 'page1.png');
    const invalidItem = items.find((i) => i.file.name === 'story.txt');

    expect(validItem?.status).toBe('pending');
    expect(validItem?.clientError).toBeUndefined();

    expect(invalidItem?.status).toBe('error');
    expect(invalidItem?.clientError).toBeDefined();
  });

  it('removes a file from the queue by id', () => {
    const file = new File(['img'], 'test.png', { type: 'image/png' });
    useUploadQueueStore.getState().addFiles([file]);

    const itemId = useUploadQueueStore.getState().items[0]!.id;
    useUploadQueueStore.getState().removeFile(itemId);

    expect(useUploadQueueStore.getState().items.length).toBe(0);
  });

  it('clears all items from the queue', () => {
    const f1 = new File(['a'], 'p1.png', { type: 'image/png' });
    const f2 = new File(['b'], 'p2.png', { type: 'image/png' });

    useUploadQueueStore.getState().addFiles([f1, f2]);
    expect(useUploadQueueStore.getState().items.length).toBe(2);

    useUploadQueueStore.getState().clearQueue();
    expect(useUploadQueueStore.getState().items.length).toBe(0);
  });
});

